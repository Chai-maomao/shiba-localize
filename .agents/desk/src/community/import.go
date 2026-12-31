package main

import (
	"bytes"
	"encoding/csv"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"

	pica "github.com/niuhuan/pica-go"
)

// Offline only. The input can use arbitrary aliases in place of user IDs.
// Never echo raw input or reader identifiers, even in a validation error.
type exportComment struct {
	ID       string `json:"id"`
	NativeID string `json:"_id"`
	UserID   string `json:"user_id"`
	Creator  struct {
		ID string `json:"_id"`
	} `json:"_user"`
	Text         string          `json:"text"`
	Content      string          `json:"content"`
	Parent       string          `json:"parent_id"`
	ParentNative string          `json:"_parent"`
	When         string          `json:"created_at"`
	Vote         int             `json:"likes"`
	VoteNative   int             `json:"likesCount"`
	Hide         bool            `json:"hide"`
	Replies      []exportComment `json:"replies"`
}
type exportBook struct {
	ID         string          `json:"id"`
	NativeID   string          `json:"_id"`
	Title      string          `json:"title"`
	Author     string          `json:"author"`
	Tags       []string        `json:"tags"`
	Categories []string        `json:"categories"`
	Team       string          `json:"chineseTeam"`
	PageCount  int             `json:"pagesCount"`
	Comments   []exportComment `json:"comments"`
}

func first(s ...string) string {
	for _, x := range s {
		if x = strings.TrimSpace(x); x != "" {
			return x
		}
	}
	return ""
}
func parseTime(s string, loc *time.Location) time.Time {
	s = strings.TrimSpace(s)
	for _, layout := range []string{time.RFC3339Nano, "2006-01-02 15:04:05", "2006-01-02 15:04", "2006-01-02", "2006/1/2 15:04", "2006/1/2"} {
		if t, err := time.ParseInLocation(layout, s, loc); err == nil {
			return t
		}
	}
	if n, err := strconv.ParseInt(s, 10, 64); err == nil {
		switch len(s) {
		case 10:
			return time.Unix(n, 0)
		case 13:
			return time.UnixMilli(n)
		}
	}
	return time.Time{}
}
func (c exportComment) flatten(all *[]comment, parent string, loc *time.Location, depth int) error {
	if depth > 10 || len(*all) >= 200000 {
		return errors.New("回复嵌套或数量超过单次导入限制")
	}
	id := first(c.ID, c.NativeID)
	if c.Hide {
		return nil
	}
	body := first(c.Text, c.Content)
	if body == "" {
		return errors.New("有留言缺少正文。请检查 text 或 content 列")
	}
	if utf8.RuneCountInString(body) > 30000 {
		return errors.New("有记录过长，请检查评论字段")
	}
	if c.Vote < 0 || c.VoteNative < 0 {
		return errors.New("获赞数须为非负数")
	}
	if len(c.Replies) > 0 && id == "" {
		return errors.New("有楼中楼的主评论需要唯一的评论 ID")
	}
	*all = append(*all, comment{ID: id, User: first(c.UserID, c.Creator.ID), Parent: first(parent, c.Parent, c.ParentNative), Text: body, Date: parseTime(c.When, loc), Likes: max(c.Vote, c.VoteNative)})
	for _, child := range c.Replies {
		if err := child.flatten(all, id, loc, depth+1); err != nil {
			return err
		}
	}
	return nil
}

var tagSep = regexp.MustCompile("[,，;；|、\\n]+")

func readTable(data []byte) ([]exportBook, error) {
	r := csv.NewReader(bytes.NewReader(data))
	head, err := r.Read()
	if err != nil {
		return nil, errors.New("无法读取 CSV 首行")
	}
	column := map[string]int{}
	for i, n := range head {
		k := strings.ToLower(strings.TrimSpace(n))
		if _, ok := column[k]; ok {
			return nil, errors.New("表头重复")
		}
		column[k] = i
	}
	field := func(row []string, names ...string) string {
		for _, n := range names {
			if idx, ok := column[n]; ok && strings.TrimSpace(row[idx]) != "" {
				return strings.TrimSpace(row[idx])
			}
		}
		return ""
	}
	result := []exportBook{}
	keys := map[string]int{}
	for i := 2; ; i++ {
		row, e := r.Read()
		if e == io.EOF {
			break
		}
		if e != nil {
			return nil, fmt.Errorf("CSV 第 %d 条的引号或列数有误", i)
		}
		id := field(row, "book_id", "comic_id", "作品id", "本子id")
		title := field(row, "title", "作品", "标题", "书名")
		if id == "" {
			return nil, fmt.Errorf("CSV 第 %d 条缺作品 ID", i)
		}
		idx, ok := keys[id]
		if !ok {
			if title == "" {
				return nil, fmt.Errorf("CSV 第 %d 条缺标题", i)
			}
			num := field(row, "pages", "pagescount", "页数", "作品页数")
			pages := 0
			if num != "" {
				pages, e = strconv.Atoi(num)
				if e != nil || pages < 0 {
					return nil, fmt.Errorf("CSV 第 %d 条的页数无效", i)
				}
			}
			idx = len(result)
			keys[id] = idx
			result = append(result, exportBook{ID: id, Title: title, Author: field(row, "author", "作者"), Team: field(row, "chineseteam", "汉化组"), PageCount: pages})
		}
		item := &result[idx]
		if title != "" && item.Title != title {
			return nil, fmt.Errorf("CSV 第 %d 条标题与同 ID 前文不符", i)
		}
		for _, s := range []string{field(row, "tags", "标签"), field(row, "categories", "分类")} {
			if s != "" {
				item.Tags = append(item.Tags, tagSep.Split(s, -1)...)
			}
		}
		if team := field(row, "chineseteam", "汉化组"); teamKnown(team) {
			item.Team = team
		}
		if a := field(row, "author", "作者"); a != "" {
			if item.Author != "" && item.Author != a {
				return nil, fmt.Errorf("CSV 第 %d 条作者与同 ID 前文不符", i)
			}
			item.Author = a
		}
		body := field(row, "text", "content", "正文", "评论", "评论正文")
		cmid := field(row, "comment_id", "评论id")
		if body == "" {
			if cmid != "" || field(row, "user_id", "用户id", "读者代号") != "" {
				return nil, fmt.Errorf("CSV 第 %d 条缺评论正文", i)
			}
			continue
		}
		vote := field(row, "likes", "likescount", "获赞", "赞数")
		likes := 0
		if vote != "" {
			likes, e = strconv.Atoi(vote)
			if e != nil || likes < 0 {
				return nil, fmt.Errorf("CSV 第 %d 条的赞数无效", i)
			}
		}
		item.Comments = append(item.Comments, exportComment{ID: cmid, UserID: field(row, "user_id", "用户id", "读者代号"), Text: body,
			Parent: field(row, "parent_id", "主评论id", "父评论id"), Vote: likes, When: field(row, "created_at", "时间", "发表时间", "评论时间"),
			Hide: anyPart(strings.ToLower(field(row, "hide", "隐藏")), "true", "是", "1")})
	}
	return result, nil
}
func importFile(path string, now time.Time) (*Results, error) {
	f, e := os.Open(path)
	if e != nil {
		return nil, errors.New("无法打开导入文件")
	}
	defer f.Close()
	const size = 48 << 20
	data, e := io.ReadAll(io.LimitReader(f, size+1))
	if e != nil || len(data) > size {
		return nil, errors.New("单个导入文件最多 48 MB")
	}
	data = bytes.TrimSpace(bytes.TrimPrefix(data, []byte{0xef, 0xbb, 0xbf}))
	if len(data) == 0 || !utf8.Valid(data) {
		return nil, errors.New("导入文件须为非空 UTF-8 文本")
	}
	var books []exportBook
	demo := false
	switch strings.ToLower(filepath.Ext(path)) {
	case ".csv":
		books, e = readTable(data)
		demo = len(books) > 0
		for _, b := range books {
			if !strings.HasPrefix(b.ID, "demo-") {
				demo = false
			}
		}
		if e != nil {
			return nil, e
		}
	case ".json":
		if data[0] == '[' {
			e = json.Unmarshal(data, &books)
		} else {
			var doc struct {
				Books []exportBook
				Demo  bool
			}
			e = json.Unmarshal(data, &doc)
			books = doc.Books
			demo = doc.Demo
		}
		if e != nil {
			return nil, errors.New("JSON 格式不符，请对照附带的导入样例。ID 使用字符串")
		}
	default:
		return nil, errors.New("导入支持 .json 或 .csv 文件")
	}
	if len(books) == 0 {
		return nil, errors.New("没有作品记录，请核对导入字段")
	}
	return localResults(books, demo, now)
}
func localResults(books []exportBook, demo bool, now time.Time) (*Results, error) {
	res := &Results{Entries: []Entry{}, Time: now, Checked: len(books), Details: len(books), Demo: demo, Routes: []string{"本机导入，未发起网络请求"}, Skip: map[string]int{}}
	ids := map[string]bool{}
	known := map[string]bool{}
	var candidateKeys []string
	read := 0
	for i, b := range books {
		id := first(b.ID, b.NativeID)
		if id == "" || len(id) > 150 || strings.TrimSpace(b.Title) == "" || b.PageCount < 0 {
			return nil, fmt.Errorf("第 %d 部缺作品 ID、标题或页数无效", i+1)
		}
		if ids[id] {
			return nil, fmt.Errorf("第 %d 部的 ID 重复，请合并到同一条目的 comments 下", i+1)
		}
		ids[id] = true
		info := &pica.ComicInfo{ComicSimple: pica.ComicSimple{Id: id, Title: b.Title, Author: b.Author, PagesCount: b.PageCount, Categories: b.Categories}, Tags: b.Tags, ChineseTeam: b.Team}
		work, why := identify(info)
		k := editionKey(info.ComicSimple)
		if why != "" {
			if why == "中文标记" && k != "" {
				known[k] = true
			}
			res.Skip[why]++
			continue
		}
		var items []comment
		for _, v := range b.Comments {
			if e := v.flatten(&items, "", now.Location(), 0); e != nil {
				return nil, fmt.Errorf("第 %d 部，%w", i+1, e)
			}
		}
		row := Entry{Work: work, Counts: summarize(items, now), CrossCheck: "导入范围内未匹配", Imported: true}
		read += row.Read
		if row.Read == 0 {
			row.Note = "没有可用的评论"
		}
		res.Entries = append(res.Entries, row)
		candidateKeys = append(candidateKeys, k)
	}
	if len(res.Entries) > 0 && read == 0 {
		return nil, errors.New("所有候选都没有可读评论，请核对导出字段是否包含评论正文")
	}
	for i, k := range candidateKeys {
		if known[k] {
			res.Entries[i].CrossCheck = "匹配到中文条目"
		}
	}
	return res, nil
}
