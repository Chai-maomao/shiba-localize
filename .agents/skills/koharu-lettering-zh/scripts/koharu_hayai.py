"""Offline batched Hayai OCR v2.7 for dialogue crops. No remote code or model downloads.

PyTorch adaptation of Koharu's hayai_ocr processor and inference (d72fc4d7).
Copyright (c) 2025-2026 Mayo Takanashi and Koharu contributors. See koharu-mit.txt.
"""
import math
import numpy as np
import torch
from torch.nn import functional as F
from torch.nn.utils.rnn import pad_sequence
from PIL import Image
from safetensors.torch import load_file
from tokenizers import Tokenizer

def crop_grid(h,w):
    """Smallest useful patch budget, retaining thin columns at high aspect ratios."""
    def tier(limit):
        def cells(r):return max(1,math.ceil(h*r/16)),max(1,math.ceil(w*r/16))
        def search(low,high,n):
            while high-low>=1.e-5:
                m=(low+high)/2
                if math.prod(cells(m))<=n:low=m
                else:high=m
            return low
        scale=search(1.e-5,4.,limit)
        if math.prod(cells(scale))<64:scale=search(scale,100.,64)
        a,b=cells(scale)
        return (a,b),a*b,min(16*a/h,16*b/w)
    (t,n,s),(t2,n2,s2),(t3,n3,s3),(t4,n4,s4),(t5,n5,_)=map(tier,[128,192,256,384,512])
    a=max(h,w)/min(h,w)
    wide=w/h>1.3
    square=.77<=w/h<=1.30
    if n==n5 or not square and ((s>=1.65 and a<3.8 and not wide) or (s>=2.35 and a<3.2 and wide)):return t
    if not square and (s4<1.05 or (a>=5.5 and s4<1.55) or (a>=7.5 and s4<2)):return t5
    if n4>n3 and (s3<1.28 or (square and s3<2.2) or (wide and s3<1.45) or
                  (a>=3.8 and s3<1.75) or (a>=5 and s3<2.2)):return t4
    if n==n2:return t
    if n3==n2 or not square and ((s2>=1.55 and a<3.6 and not wide) or (s2>=1.85 and a<3 and wide)):return t2
    return t3

class Weights:
    def __init__(self,folder,device):
        self.device=device
        self.dtype=torch.float16 if str(device).startswith("cuda") else torch.float32
        values=load_file(folder/'model.safetensors',device='cpu')
        self.w={k:v.to(device=device,dtype=self.dtype) for k,v in values.items() if v.is_floating_point()}
    def lin(self,x,p):
        return F.linear(x,self.w[p+'.weight'],self.w.get(p+'.bias'))
    def norm(self,x,p,eps=1.e-6):
        return F.layer_norm(x,(x.shape[-1],),self.w[p+'.weight'],self.w[p+'.bias'],eps)
    def rms(self,x,p):
        return F.rms_norm(x.float(),(x.shape[-1],),eps=1.e-6).to(x.dtype)*self.w[p+'.weight']
    @staticmethod
    def heads(x):
        return x.unflatten(-1,(-1,64)).transpose(1,2)
    @staticmethod
    def merge(x):
        return x.transpose(1,2).flatten(-2)

class Hayai(Weights):
    def __init__(self,folder,device):
        super().__init__(folder,device)
        self.tokenizer=Tokenizer.from_file(str(folder/'tokenizer.json'))
        self.bos,self.eos,self.pad=[self.tokenizer.token_to_id(t) for t in ('<bos>','<eos>','<pad>')]
        self.freq=10000.**(-torch.arange(16,device=device).float()/16.)
        self.text_angles=(64+torch.arange(128,device=device))[:,None]*self.freq.repeat(2)

    def vision(self,images,grids):
        patches=[]; positions=[]
        p="vision_encoder.vision_model."
        base=self.w[p+"embeddings.position_embedding.weight"].T.reshape(1,768,16,16).float()
        for img,(h,w) in zip(images,grids):
            rgb=np.array(img.convert("RGB").resize((w*16,h*16),Image.Resampling.BILINEAR))
            patches.append(torch.from_numpy(rgb).reshape(h,16,w,16,3).transpose(1,2).reshape(-1,768))
            pos=F.interpolate(base,(h,w),mode="bilinear",align_corners=False,antialias=True)
            positions.append(pos.reshape(768,-1).T.to(self.dtype))
        tokens=pad_sequence(patches,batch_first=True).to(self.device).float()/127.5-1.
        x=self.lin(tokens.to(self.dtype),p+"embeddings.patch_embedding")+pad_sequence(positions,batch_first=True)
        valid=torch.arange(x.shape[1],device=self.device)[None,:]<torch.tensor([h*w for h,w in grids],device=self.device)[:,None]
        history=[]
        for i in range(12):
            history.append(x)
            k=p+f"encoder.layers.{i}."
            z=self.norm(x,k+"layer_norm1")
            q,k0,v=[self.heads(self.lin(z,k+"self_attn."+t+"_proj")) for t in "qkv"]
            z=F.scaled_dot_product_attention(q,k0,v,attn_mask=valid[:,None,None,:])
            x=x+self.lin(self.merge(z),k+"self_attn.out_proj")
            z=self.lin(self.norm(x,k+"layer_norm2"),k+"mlp.fc1")
            x=x+self.lin(F.gelu(z,approximate="tanh"),k+"mlp.fc2")
        return self.norm(x,p+"post_layernorm"),torch.stack(history,0)

    def project(self,x,history,grids):
        p="decoder.projector."
        merged=[((h+1)//2,(w+1)//2) for h,w in grids]
        n=max(h*w for h,w in merged)
        pos=torch.arange(n,device=self.device)
        blocks=[]; hood=[]; ranks=[]; valid=[]; angles=[]
        for (h,w),(a,b) in zip(grids,merged):
            row=(pos//b).clamp_max(a-1); col=pos%b
            blocks.append(torch.stack([((row*2+i).clamp_max(h-1)*w+(col*2+j).clamp_max(w-1))
                                       for i in (0,1) for j in (0,1)],1))
            hood.append(torch.stack([(row+i).clamp(0,a-1)*b+(col+j).clamp(0,b-1)
                                     for i in (-1,0,1) for j in (-1,0,1)],1))
            ranks.append(torch.stack((pos,(b-1-col)*a+row)))
            valid.append(pos<a*b)
            angles.append(torch.cat((row[:,None]*self.freq,col[:,None]*self.freq),1))
        batch=torch.arange(len(grids),device=self.device)[:,None,None]
        ids=torch.stack(blocks)
        cells=x[batch,ids].transpose(2,3).flatten(2)
        z=self.lin(F.gelu(self.lin(self.norm(cells,p+'norm',1.e-5),p+"mlp.0")),p+"mlp.2")
        z=z+(z[batch,torch.stack(hood)]*self.w[p+"dw_weight"]).sum(2)+self.w[p+"dw_bias"]
        f=p+"causal_flow."
        q,k,v=self.lin(self.rms(z,f+"norm"),f+"wqkv").view(len(grids),n,3,8,64).permute(2,0,3,1,4)
        rank=torch.stack(ranks)
        valid=torch.stack(valid)
        allowed=(rank[:,:,:,None]>=rank[:,:,None,:])&valid[:,None,None,:]
        a=F.scaled_dot_product_attention(q,k,v,attn_mask=allowed.repeat_interleave(4,dim=1))
        z=self.rms(z+self.lin(self.merge(a),f+'wo')*self.w[f+'flow_gate'],p+'out_norm')
        f="decoder.depth_fusion."
        pooled=history[:,batch,ids].mean(3)
        scale=torch.stack([self.w[f+f"norms.{j}.weight"] for j in range(12)])[:,None,None,:]
        projected=self.lin(F.rms_norm(pooled.float(),(768,),eps=1.e-6).to(self.dtype)*scale,f+'wo')
        depth=torch.einsum('ij,jbnd->ibnd',self.w[f+'depth_logits'].float().softmax(-1).to(self.dtype),projected)
        return z,depth*self.w[f+'gamma'][:,None,None,:],valid,torch.stack(angles)

    @torch.inference_mode()
    def recognize(self,images):
        if not images:return []
        if len(images)>20:
            return [r for i in range(0,len(images),20) for r in self.recognize(images[i:i+20])]
        grids=[crop_grid(im.height,im.width) for im in images]
        vis,depth,valid,rope=self.project(*self.vision(images,grids),grids)
        b,n,_=vis.shape
        current=torch.full((b,1),self.bos,device=self.device,dtype=torch.long)
        caches=[None]*12
        result=[[] for _ in images];done=[False]*b
        for step in range(128):
            x=F.embedding(current,self.w["decoder.token_embeddings.weight"])
            angles=self.text_angles[step:step+1].expand(b,-1,-1)
            mask=F.pad(valid,(0,step+1),value=True)[:,None,None,:]
            if not step:
                x=torch.cat((vis,x),1);angles=torch.cat((rope,angles),1)
                mask=mask.expand(-1,-1,n+1,-1).clone()
                mask[:,:,:n,-1]=False
            cos=angles.cos()[:,None];sin=angles.sin()[:,None]
            def rotate(t):
                a,c=t.float().unflatten(-1,(32,2)).unbind(-1)
                return torch.stack((a*cos-c*sin,a*sin+c*cos),-1).flatten(-2).to(self.dtype)
            for j in range(12):
                k=f"decoder.layers.{j}."
                if not step:x[:,:n]+=depth[j]
                z=self.rms(x,k+"attn_norm");f=k+"attn."
                q=rotate(self.rms(self.heads(self.lin(z,f+"w_q")),f+"q_norm"))
                key=rotate(self.rms(self.heads(self.lin(z,f+"w_k")),f+"k_norm"))
                value=self.heads(self.lin(z,f+"w_v"))
                if step:
                    key,value=[torch.cat((c,t),2) for c,t in zip(caches[j],(key,value))]
                caches[j]=(key,value)
                a=F.scaled_dot_product_attention(q,key.repeat_interleave(4,1),value.repeat_interleave(4,1),attn_mask=mask)
                x=x+self.lin(self.merge(a),f+"w_o")*self.w[k+"attn_res_scale"]
                z=self.rms(x,k+"ffn_norm"); f=k+'ffn.'
                ffn=F.silu(self.lin(z,f+"w_gate"))*self.lin(z,f+"w_up")
                x=x+self.lin(ffn,f+"w_down")*self.w[k+"ffn_res_scale"]
            logits=self.lin(self.rms(x[:,-1:],"decoder.final_norm"),"decoder.output_head")
            current=logits.argmax(-1)
            for row,t in enumerate(current.flatten().tolist()):
                if t in (self.eos,self.pad):done[row]=True
                if not done[row]:result[row].append(t)
            if all(done):break
        return self.tokenizer.decode_batch(result,skip_special_tokens=True)
