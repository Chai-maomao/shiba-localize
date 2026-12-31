package main

import (
	"bytes"
	_ "embed"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"html/template"
	"os"
	"path/filepath"
	"strings"
	"time"
)

//go:embed report.html
var templateSource string

func example(now time.Time) *Results {
	// Fictitious stories and authors, no account or network required.
	res := &Results{Time: now, Checked: 10, Details: 8, Demo: true, Routes: []string{"演示 · 虚构数据"}, Entries: []Entry{}, Skip: map[string]int{"中文标记": 2, "缺少所选类型标签": 1, "其他语言或无字": 1}}
	names := []string{"雨宿りの手紙", "月光と栞", "きみが待つ駅", "金曜日の青", "窓辺の朝", "星の地図"}
	authors := []string{"风铃印刷室", "云谷", "纸页社", "星灯", "北岸社", "芥子室"}
	for i, n := range []int{9, 6, 8, 5, 2, 0} {
		e := Entry{Work: Work{ID: fmt.Sprintf("demo-%02d", i+1), Title: names[i], Author: authors[i], Format: "同人线索", Language: "生肉标记", Pages: 18 + i*4},
			MainPages: 2, AvailablePages: 2, ReplyPages: 1, ReplyThreads: 1, ReplyThreadsRead: 1, FinishedMain: true, FinishedReplies: true, CrossCheck: "未查同作者"}
		comments := []comment{{ID: "parent", Text: "期待更新", User: "person-a"}, {User: "person-b", Text: "等更新"}, {User: "person-c", Text: "风景画得真好"}}
		for j := 0; j < n; j++ {
			comments = append(comments, comment{ID: itoa(j), User: "u" + itoa(j), Text: "求汉化", Date: now.AddDate(0, 0, -j*19-i*3)})
		}
		if n > 0 {
			comments = append(comments, comment{User: "u0", Text: "求熟肉！", Date: now.AddDate(0, 0, -5)}, comment{User: "person-a", Text: "+1", Parent: "0"})
		}
		if i == 0 {
			e.CrossCheck = "同作者首页未匹配"
		}
		if i == 1 {
			e.AvailablePages = 5
			e.FinishedMain = false
		}
		if i == 2 {
			comments = append(comments, comment{User: "person-d", Text: "站内有汉化了"})
		}
		if i == 3 {
			e.Language = "标题有假名"
			e.Format = "类型待核"
		}
		e.Counts = summarize(comments, now)
		res.Entries = append(res.Entries, e)
	}
	return res
}
func spreadsheet(s string) string {
	s = strings.TrimSpace(s)
	if s != "" && strings.ContainsAny(s[:1], "=+-@") {
		return "'" + s
	}
	return s
}
func exportCSV(r *Results, min int) ([]byte, error) {
	var buf bytes.Buffer
	buf.Write([]byte{0xef, 0xbb, 0xbf})
	w := csv.NewWriter(&buf)
	w.UseCRLF = true
	w.Write([]string{"样本", "分组", "作品", "作者", "作品ID", "作品页数", "作品类型", "原文依据", "明确求译人数", "近90天明确求译人数", "只附议人数", "只提阅读困难人数", "不明身份求译条数", "无时间求译人数", "最近请求日期", "求译留言获赞合计", "疑似有中文版的留言", "疑似接坑的留言", "同作者查重", "已读主评与回复合计", "已读主评页", "主评页总数", "已读回复页", "已读回复串", "发现回复串", "采样情况", "备注", "该作品采样时间"})
	kind := "采集"
	if r.Demo {
		kind = "演示"
	}
	for _, e := range r.Entries {
		source := kind
		if e.Gallery() != "" {
			source = "E-Hentai"
		} else if r.EHentai {
			source = "哔咔"
		}
		line := []string{source, e.Tier(min), e.Title, e.Author, e.ID, itoa(e.Pages), e.Format, e.Language, itoa(e.Strong), itoa(e.Recent), itoa(e.Agree), itoa(e.Weak), itoa(e.Unknown), itoa(e.Undated), e.Last, itoa(e.RequestLikes), itoa(e.Leads), itoa(e.Doing), e.CrossCheck, itoa(e.Read), itoa(e.MainPages), itoa(e.AvailablePages), itoa(e.ReplyPages), itoa(e.ReplyThreadsRead), itoa(e.ReplyThreads), e.Coverage(), e.Note, e.SampledAt}
		for i, x := range line {
			line[i] = spreadsheet(x)
		}
		if err := w.Write(line); err != nil {
			return nil, err
		}
	}
	w.Flush()
	return buf.Bytes(), w.Error()
}
func exportHTML(r *Results, min int) ([]byte, error) {
	t, err := template.New("report").Funcs(template.FuncMap{
		"topic": func() string { return topic.Name },
		"tier":  func(e Entry) string { return e.Tier(min) },
		"meter": func(e Entry) int {
			v := 1
			for _, b := range r.Entries {
				if b.Strong > v {
					v = b.Strong
				}
			}
			return 100 * e.Strong / v
		},
	}).Parse(templateSource)
	if err != nil {
		return nil, err
	}
	var buf bytes.Buffer
	stats := struct {
		*Results
		Date                     string
		Min, Read, Ready, Checks int
	}{Results: r, Date: r.Time.Format("2006.01.02 15:04"), Min: min}
	for _, e := range r.Entries {
		stats.Read += e.Read
		if e.Tier(min) == "优先看" {
			stats.Ready++
		}
		if e.Tier(min) == "先查版本" {
			stats.Checks++
		}
	}
	if err = t.Execute(&buf, stats); err != nil {
		return nil, err
	}
	return buf.Bytes(), nil
}
func pendingCSV(r *Results) ([]byte, error) {
	var buf bytes.Buffer
	buf.Write([]byte{0xef, 0xbb, 0xbf})
	w := csv.NewWriter(&buf)
	w.UseCRLF = true
	w.Write([]string{"作品", "作者", "作品ID", "作品页数", "作品类型", "原文依据", "详情显示的评论总数（非求译人数）", "本轮状态", "待补采原因"})
	for _, e := range r.Pending {
		state := "求译人数未知"
		if e.Partial {
			state = "已有部分样本，待补全"
		}
		row := []string{e.Title, e.Author, e.ID, itoa(e.Pages), e.Format, e.Language, itoa(e.SiteComments), state, e.Reason}
		for i, v := range row {
			row[i] = spreadsheet(v)
		}
		if err := w.Write(row); err != nil {
			return nil, err
		}
	}
	w.Flush()
	return buf.Bytes(), w.Error()
}
func reportHTMLName(r *Results) string {
	if len(r.Entries) == 0 && len(r.Pending) > 0 {
		return "待补采作品.html"
	}
	if len(r.Entries) == 0 && r.Stop != "" {
		return "采样记录.html"
	}
	return "求汉化榜.html"
}
func writeResults(r *Results, min int, dir string) error {
	j, err := json.MarshalIndent(r, "", "  ")
	if err != nil {
		return err
	}
	data, err := exportCSV(r, min)
	if err != nil {
		return err
	}
	h, err := exportHTML(r, min)
	if err != nil {
		return err
	}
	if err = os.MkdirAll(filepath.Dir(dir), 0700); err != nil {
		return err
	}
	if err = os.Mkdir(dir, 0700); err != nil {
		return err
	}
	type file struct {
		name string
		data []byte
	}
	files := []file{{"汇总.json", j}, {reportHTMLName(r), h}}
	if len(r.Entries) > 0 || len(r.Pending) == 0 && r.Stop == "" {
		files = append(files, file{"选本表.csv", data})
	}
	if len(r.Pending) > 0 {
		pending, err := pendingCSV(r)
		if err != nil {
			return err
		}
		files = append(files, file{"待补采作品.csv", pending})
	}
	for _, x := range files {
		f, err := os.OpenFile(filepath.Join(dir, x.name), os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			return err
		}
		_, e := f.Write(x.data)
		err = f.Close()
		if e != nil {
			return e
		}
		if err != nil {
			return err
		}
	}
	return nil
}
