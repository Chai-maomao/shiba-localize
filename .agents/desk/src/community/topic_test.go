package main

import (
    "testing"
    "time"
    "strings"
    "encoding/json"
    pica "github.com/niuhuan/pica-go"
)

func setTestTopic(t *testing.T, id string){
    t.Helper()
    old:=topic.ID
    if !chooseTopic(id){t.Fatal("unknown topic",id)}
    t.Cleanup(func(){chooseTopic(old)})
}

func TestNeutralMenu(t *testing.T){
    setTestTopic(t,"all")
    var list []topicDef
    if json.Unmarshal([]byte(strings.TrimPrefix(string(topicJSON),"\ufeff")),&list)!=nil||len(list)<12{t.Fatal("menu")}
    for _,v:=range list{
        if !chooseTopic(v.ID){t.Fatal(v.ID)}
        in:=&pica.ComicInfo{ComicSimple:pica.ComicSimple{Title:"旅の記録",Categories:[]string{"生肉"}},Tags:[]string{v.Tag}}
        if _,why:=identify(in);why!=""{t.Fatal(v.ID,why)}
        if v.ID!="all"&&v.ID!="gl"{
            in.Tags=[]string{"百合"}
            if _,why:=identify(in);why==""{t.Fatal("leak",v.ID)}
        }
        if v.ID!="all"&&v.ID!="fan"&&!ehMatch("ta_"+v.EH){t.Fatal("eh",v.ID)}
        if v.ID!="gl"&&strings.Contains(ehSearch,"female:yuri"){t.Fatal("query leak")}
        r:=emptySite(false);r.Time=time.Now()
        b,err:=exportHTML(r,3)
        if err!=nil||!strings.Contains(string(b),v.Name)||strings.Contains(string(b),"百合本求汉化榜"){t.Fatal("html",v.Name,err)}
    }
    if chooseTopic("../unknown"){t.Fatal("accepted")}
}
