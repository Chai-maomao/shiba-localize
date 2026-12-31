package main

import (
	"context"
	"errors"
	pica "github.com/niuhuan/pica-go"
	"io"
	"net/http"
	"strings"
	"testing"
	"time"
)

func TestDemandBoundary(t *testing.T) {
	tests := map[intent][]string{
		request:  {"有没有汉化版", "求个熟肉吧", "蹲一個中文翻譯", "许愿哪位太太能帮忙汉化", "有人汉化吗？", "这本有汉化就好了", "有汉化就好了", "如果有熟肉就好了", "要是有汉化就好了", "什么时候才会有熟肉啊", "求汉化求汉化求汉化", "有汉化喊我", "求大佬嵌个中文", "救命，蹲个翻译版", "有没有哪位可以帮忙汉化", "有没有汉化组能接一下这本", "请大佬汉化", "翻译一下这本吧", "等了两年还没人汉化", "等熟肉出来了踢我", "蹲翻译+1", "求求有生之年能等到汉化", "希望有生之年能看到中文版", "大佬求个汉化", "有沒有中文啊", "求漢化orz", "汉化出了叫我一下", "求翻译这本"},
		none:     {"求作者其他作品的汉化", "求大佬翻译第三页", "求翻译一下标题", "求这页的翻译", "我不求汉化了", "不需要有人汉化", "求个软件可以翻译的", "求机翻工具", "楼上不要催汉化", "求汉化组名", "别来这求汉化", "我不想看汉化", "没必要汉化", "不求汉化只求更新", "汉化组辛苦了", "求翻译这几个字", "求英译本", "求其他本子的汉化", "希望没人汉化", "我只想求生肉，不需要汉化", "能看懂，不用翻译", "我懂日语不要翻译", "求汉化组的联系方式", "有人求翻译么", "没翻译也可以看", "请问汉化组还招人吗", "有人问有汉化吗", "不用等汉化了", "翻译成英文行吗", "求把这个词翻译一下", "有没有中文配音", "求个汉化插件", "求翻译最后一句"},
		lead:     {"已经有汉化，搜作者名", "刚找到熟肉", "汉化组已经翻译这本了", "站内已经有了熟肉", "汉化版在隔壁", "汉化版传了", "这本汉化过了", "这本我看过汉化版", "这本有中文版了", "不用再求了，已经出熟肉了", "求汉化版链接", "汉化版有了哦", "感谢汉化组的劳动"},
		underway: {"这本已经有人接了", "有人在翻译了", "這本我接坑了", "这个我来翻译", "正在汉化中"},
	}
	n := 0
	for want, words := range tests {
		for _, w := range words {
			n++
			if v := classify(w, false); v != want {
				t.Errorf("%s got %d want %d", w, v, want)
			}
		}
	}
	t.Logf("tested %d boundary examples", n)
}

type sampledSource struct {
	source
	calls     []string
	interrupt bool
}

func (p *sampledSource) ComicCommentsPage(id string, page int) (*pica.CommentsPage, error) {
	p.calls = append(p.calls, "main"+itoa(page))
	reply := func(n, text string, num int) pica.Comment {
		return pica.Comment{CommentBase: pica.CommentBase{Id: "a" + n, User: pica.CommentUser{UserBasic: pica.UserBasic{Id: "reader" + n}}, Content: text, CommentsCount: num}}
	}
	pg := &pica.CommentsPage{PageData: pica.PageData{Page: page, Pages: 2, Total: 4, Limit: 2}}
	if page == 1 {
		pg.Docs = []pica.Comment{reply("1", "可爱", 1), reply("2", "求汉化！", 2)}
	} else {
		if p.interrupt {
			return nil, errors.New("fake error")
		}
		pg.Docs = []pica.Comment{reply("2", "求汉化！", 2), reply("3", "蹲一个汉化", 0)}
	}
	return pg, nil
}
func (p *sampledSource) CommentChildren(id string, page int) (*pica.CommentChildrenPage, error) {
	p.calls = append(p.calls, id+"-"+itoa(page))
	count := 1
	if id == "a2" {
		count = 2
	}
	row := pica.CommentChild{}
	row.Id = id + "-" + itoa(page)
	row.User.Id = "person" + itoa(page)
	row.Parent = id
	row.Content = "同求"
	return &pica.CommentChildrenPage{PageData: pica.PageData{Page: page, Pages: count, Total: count, Limit: 1}, Docs: []pica.CommentChild{row}}, nil
}
func TestPageBudgets(t *testing.T) {
	cfg := defaultOptions()
	cfg.Children = 1
	src := new(sampledSource)
	w := Work{ID: "a"}
	row, err := scanWork(src, cfg, w, time.Now())
	if err != nil || row.Strong != 2 || row.Agree != 1 || row.Read != 4 || row.FinishedReplies || len(src.calls) != 3 || src.calls[2] != "a2-1" {
		t.Error("priority and dedup", row, src.calls)
	}
	cfg.Children = 3
	src = new(sampledSource)
	row, err = scanWork(src, cfg, w, time.Now())
	if err != nil || !row.FinishedReplies || row.Agree != 2 || row.Read != 6 || len(src.calls) != 5 || src.calls[3] != "a1-1" || src.calls[4] != "a2-2" {
		t.Error("round-robin", row, src.calls)
	}
	src = &sampledSource{interrupt: true}
	row, err = scanWork(src, cfg, w, time.Now())
	if err == nil || row.Strong != 1 || row.FinishedMain || row.FinishedReplies || row.Note == "" {
		t.Error("partial page")
	}
}
func TestOnlyLocalDiagnosis(t *testing.T) {
	g := &guard{root: context.Background(), limit: 10, network: fakeRoundTrip(func(r *http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: 400, Body: io.NopCloser(strings.NewReader(`{"message":"invalid credentials", "reason":"private-text"}`))}, nil
	})}
	req, _ := http.NewRequest("POST", "https://picaapi.picacomic.com/auth/sign-in", nil)
	_, err := g.RoundTrip(req)
	if err == nil || !strings.Contains(err.Error(), "账号或密码") || strings.Contains(err.Error(), "private-text") {
		t.Error("error diagnosis")
	}
}
