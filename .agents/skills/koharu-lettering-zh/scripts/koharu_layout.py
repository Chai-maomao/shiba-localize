"""Read-only Koharu Layout HighRes RF-DETR 2XL inference. Local safetensors only.

Adapted from Koharu's koharu_layout_highres at d72fc4d7.
Copyright (c) 2025-2026 Mayo Takanashi and Koharu contributors. See koharu-mit.txt.
"""
import math
import cv2
import torch
from torch.nn import functional as F
import numpy as np
from koharu_hayai import Weights

class Layout(Weights):
    side=1920
    thresholds=(.25,.30,.5,.4)
    def pixels(self,image):
        s=self.side
        ratio=s/max(image.size)
        h,w=max(1,round(image.height*ratio)),max(1,round(image.width*ratio))
        raw=np.asarray(image.convert('RGB'))
        padded=np.full((s,s,3),255,np.uint8)
        padded[:h,:w]=cv2.resize(raw,(w,h),interpolation=cv2.INTER_AREA if ratio<1 else cv2.INTER_LINEAR)
        x=torch.from_numpy(padded).to(self.device).float()/255.
        x=(x-x.new_tensor([.485,.456,.406]))/x.new_tensor([.229,.224,.225])
        return x.to(self.dtype).permute(2,0,1).unsqueeze(0)

    def conv(self,x,p,**kw):
        return F.conv2d(x,self.w[p+'.weight'],self.w.get(p+'.bias'),**kw)

    def backbone(self,x):
        p="backbone.0.encoder.encoder."
        k=p+"embeddings."
        x=self.conv(x,k+"patch_embeddings.projection",stride=12).flatten(2).transpose(1,2)
        x=torch.cat((self.w[k+"cls_token"],x),1)+self.w[k+"position_embeddings"]
        windows=x[:,1:].reshape(2,80,2,80,384).transpose(1,2).reshape(4,-1,384)
        x=torch.cat((x[:,:1].expand(4,1,-1),windows),1)
        out=[]
        for i in range(12):
            k=p+f"encoder.layer.{i}."
            z=self.norm(x.flatten(0,1).unsqueeze(0) if i in (3,6,9) else x,k+"norm1")
            q,key,v=[self.heads(self.lin(z,k+"attention.attention."+t)) for t in ("query","key","value")]
            # The fused kernels tile the attention, avoiding a 25,604-squared score matrix.
            if q.device.type=="cuda" and not torch.backends.cuda.is_flash_attention_available():
                a=torch.cat([F.scaled_dot_product_attention(chunk,key,v) for chunk in q.split(512,dim=2)],2)
            else:a=F.scaled_dot_product_attention(q,key,v)
            x=x+self.lin(self.merge(a),k+"attention.output.dense").reshape_as(x)*self.w[k+"layer_scale1.lambda1"]
            z=self.lin(self.norm(x,k+"norm2"),k+"mlp.fc1")
            x=x+self.lin(F.gelu(z),k+"mlp.fc2")*self.w[k+"layer_scale2.lambda1"]
            if i%3==2:
                grouped=self.norm(x,p+"layernorm")[:,1:].reshape(2,2,80,80,384)
                out.append(grouped.transpose(1,2).reshape(1,160,160,384))
        p="backbone.0.projector.stages.0."
        def cv(inp,name):
            key=p+"0."+name+"."
            z=self.conv(inp.permute(0,3,1,2),key+"conv",padding=self.w[key+"conv.weight"].shape[-1]//2)
            return F.silu(self.norm(z.permute(0,2,3,1),key+"bn"))
        pieces=list(cv(torch.cat(out,-1),"cv1").chunk(2,-1))
        for i in range(3):pieces.append(cv(cv(pieces[-1],f"m.{i}.cv1"),f"m.{i}.cv2"))
        return self.norm(cv(torch.cat(pieces,-1),"cv2"),p+"1")

    def mlp(self,x,p,depth=3):
        for layer in range(depth):
            if layer:x=F.relu(x)
            x=self.lin(x,p+".layers."+str(layer))
        return x

    @staticmethod
    def adjust(delta,box):
        return torch.cat((box[...,:2]+delta[...,:2]*box[...,2:],delta[...,2:].exp()*box[...,2:]),-1)

    def proposals(self,memory):
        a=(torch.arange(160,device=self.device)+.5)/160
        y,x=torch.meshgrid(a,a,indexing="ij")
        size=torch.full_like(y,.05)
        grid=torch.stack((x,y,size,size),-1).reshape(1,-1,4)
        valid=((grid>.01)&(grid<.99)).all(-1,keepdim=True)
        p="transformer."
        enc=self.norm(self.lin(memory*valid,p+'enc_output.0'),p+'enc_output_norm.0',1.e-5)
        select=self.lin(enc,p+'enc_out_class_embed.0').amax(-1)[0].topk(300).indices
        delta=self.mlp(enc[:,select],p+'enc_out_bbox_embed.0')
        boxes=self.adjust(delta,(grid*valid)[:,select].to(self.dtype))
        return self.adjust(self.w["refpoint_embed.weight"][None,:300],boxes)

    def cross(self,x,memory,ref,p):
        v=self.lin(memory,p+"value_proj").transpose(1,2).reshape(16,16,160,160)
        offsets=self.lin(x,p+"sampling_offsets").reshape(300,16,2,2)
        weights=self.lin(x,p+"attention_weights").reshape(300,16,2).softmax(-1).transpose(0,1)
        xy=ref[0,:,None,None,:2]+offsets*.25*ref[0,:,None,None,2:]
        locations=(xy*2-1).transpose(0,1)
        vals=F.grid_sample(v,locations,align_corners=False)
        vals=(vals*weights[:,None]).sum(-1).reshape(1,256,300).transpose(1,2)
        return self.lin(vals,p+'output_proj')

    def decoder(self,memory,ref):
        p="transformer.decoder."
        freq=10000.**(-torch.arange(64,device=self.device).float()/64.)
        angles=ref[..., [1,0,2,3]].float().unsqueeze(-1)*(2*math.pi)*freq
        encoding=torch.stack((angles.sin(),angles.cos()),-1).flatten(2).to(self.dtype)
        position=self.mlp(encoding,p+"ref_point_head",depth=2)
        x=self.w["query_feat.weight"][None,:300]
        for i in range(6):
            k=p+f'layers.{i}.'
            f=k+"self_attn."
            qkv=x+position
            q,key,v=[F.linear(z,w,b).view(1,300,8,32).transpose(1,2)
                     for z,w,b in zip((qkv,qkv,x),self.w[f+"in_proj_weight"].chunk(3),self.w[f+"in_proj_bias"].chunk(3))]
            a=F.scaled_dot_product_attention(q,key,v)
            x=self.norm(x+self.lin(self.merge(a),f+"out_proj"),k+"norm1",1.e-5)
            x=self.norm(x+self.cross(x+position,memory,ref,k+'cross_attn.'),k+'norm2',1.e-5)
            x=self.norm(x+self.lin(F.relu(self.lin(x,k+"linear1")),k+"linear2"),k+"norm3",1.e-5)
        return self.norm(x,p+"norm",1.e-5)

    def masks(self,features,queries):
        p="segmentation_head."
        x=F.interpolate(features.permute(0,3,1,2),size=(480,480),mode="bilinear",align_corners=False)
        for i in range(6):
            k=p+f"blocks.{i}."
            z=self.conv(x,k+'dwconv',padding=1,groups=256)
            z=self.lin(self.norm(z.permute(0,2,3,1),k+"norm"),k+'pwconv1')
            x=x+F.gelu(z).permute(0,3,1,2)
        x=self.conv(x,p+'spatial_features_proj').flatten(2)
        k=p+"query_features_block."
        z=self.lin(self.norm(queries,k+"norm_in",1.e-5),k+"layers.0")
        z=self.lin(queries+self.lin(F.gelu(z),k+"layers.2"),p+"query_features_proj")
        return ((z@x)+self.w[p+"bias"]).reshape(-1,480,480)

    @torch.inference_mode()
    def detect(self,image,masks=True):
        features=self.backbone(self.pixels(image))
        memory=features.flatten(1,2)
        ref=self.proposals(memory)
        x=self.decoder(memory,ref)
        boxes=self.adjust(self.mlp(x,"bbox_embed"),ref)[0].float()
        boxes=torch.cat((boxes[:,:2]-boxes[:,2:]/2,boxes[:,:2]+boxes[:,2:]/2),1)*max(image.size)
        scores,pick=self.lin(x,'class_embed').float().sigmoid().flatten().topk(160)
        ids=[];detections=[];seen=set()
        for score,idx,box in zip(scores.tolist(),pick.tolist(),boxes[pick//5].tolist()):
            q,c=divmod(idx,5)
            if c>=4 or score<=self.thresholds[c] or q in seen or not all(map(math.isfinite,box)):continue
            seen.add(q)
            if c==3:continue
            x1,y1,x2,y2=box
            x1=max(0,math.floor(x1));y1=max(0,math.floor(y1))
            x2=min(image.width,math.ceil(x2));y2=min(image.height,math.ceil(y2))
            if min(x2-x1,y2-y1)<5:continue
            ids.append(q)
            detections.append(dict(kind=("text","sfx","bubble")[c],score=round(score,4),box=[x1,y1,x2-x1,y2-y1]))
        if masks and ids:
            # Keep only a local mask per box. No page-sized mask is persisted.
            grid=self.masks(features,x[:,ids]).float().cpu().numpy()
            scale=480/max(image.size)
            for result,prob in zip(detections,grid):
                x0,y0,w,h=result['box']
                y,xp=np.mgrid[y0:y0+h,x0:x0+w].astype(np.float32)
                result['mask']=cv2.remap(prob,(xp+.5)*scale-.5,(y+.5)*scale-.5,cv2.INTER_LINEAR,borderMode=cv2.BORDER_REPLICATE)>0
        return detections
