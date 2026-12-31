package main

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"regexp"
	"strconv"
	"strings"
	"time"

	"golang.org/x/net/html"
)

const ehHost = "https://e-hentai.org"

var galleryPath = regexp.MustCompile("^/g/([0-9]+)/([a-f0-9]{10})/$")
var postDate = regexp.MustCompile("Posted on ([0-9]{1,2} [A-Za-z]+ [0-9]{4}, [0-9]{2}:[0-9]{2})")
var pageCount = regexp.MustCompile("([0-9]+) pages?")

func attr(n *html.Node, key string) string {
	if n != nil {
		for _, a := range n.Attr {
			if a.Key == key {
				return a.Val
			}
		}
	}
	return ""
}
func findNode(n *html.Node, key, value string) *html.Node {
	if n == nil {
		return nil
	}
	for x := range n.Descendants() {
		if attr(x, key) == value {
			return x
		}
	}
	return nil
}
func plain(n *html.Node) string {
	if n == nil {
		return ""
	}
	var b strings.Builder
	for x := range n.Descendants() {
		if x.Type == html.TextNode {
			b.WriteString(x.Data)
		} else if x.Data == "br" {
			b.WriteString(" ")
		}
	}
	return strings.TrimSpace(b.String())
}
func ehListing(doc *html.Node) (paths []string, next string, err error) {
	for a := range doc.Descendants() {
		if a.Data != "a" {
			continue
		}
		u, e := url.Parse(attr(a, "href"))
		if e != nil || u.Host != "" && u.Host != "e-hentai.org" {
			continue
		}
		if galleryPath.MatchString(u.Path) {
			paths = append(paths, u.Path)
		}
		if attr(a, "id") == "unext" {
			if id := u.Query().Get("next"); id != "" {
				if _, e := strconv.ParseUint(id, 10, 64); e != nil {
					return nil, "", errors.New("E-Hentai 翻页标记异常")
				}
				next = id
			}
		}
	}
	if len(paths) == 0 && !strings.Contains(plain(doc), "No hits found") {
		err = errors.New("未识别 E-Hentai 搜索页，请检查访问限制或页面变化")
	}
	return
}

func ehEntry(doc *html.Node, id string, now time.Time) (Entry, string, error) {
	byID := func(s string) *html.Node { return findNode(doc, "id", s) }
	title := plain(byID("gn"))
	jp := plain(byID("gj"))
	tags := byID("taglist")
	category := plain(byID("gdc"))
	pages := pageCount.FindStringSubmatch(plain(byID("gdd")))
	if title == "" || tags == nil || category == "" || pages == nil {
		return Entry{}, "", errors.New("未识别画廊详情")
	}
	if category != "Manga" && category != "Doujinshi" {
		return Entry{}, "非漫画或同人志", nil
	}
	var artists, groups []string
	matched := topic.ID == "all" || topic.ID == "fan" && category == "Doujinshi"
	var japanese bool
	for n := range tags.Descendants() {
		tag := attr(n, "id")
		switch {
		case ehMatch(tag):
			matched = true
		case tag == "ta_language:japanese":
			japanese = true
		case strings.HasPrefix(tag, "ta_language:"):
			return Entry{}, "其他语言或翻译标记", nil
		case strings.HasPrefix(tag, "ta_artist:"):
			artists = append(artists, plain(n))
		case strings.HasPrefix(tag, "ta_group:"):
			groups = append(groups, plain(n))
		}
	}
	if !matched || !japanese || translated(title+" "+jp) {
		return Entry{}, "类型或日文原版依据不足", nil
	}
	if len(artists) == 0 {
		artists = groups
	}
	e := Entry{Work: Work{ID: id, Title: first(jp, title), Author: strings.Join(artists, "、"), Language: "生肉标记", Format: "漫画"}, SampledAt: now.Format("2006-01-02 15:04"), CrossCheck: "未查同作者", MainPages: 1, AvailablePages: 1, FinishedMain: true, FinishedReplies: true}
	if category == "Doujinshi" {
		e.Format = "同人线索"
	}
	e.Pages, _ = strconv.Atoi(pages[1])
	e.PopularityChecked = byID("favcount") != nil
	fmt.Sscanf(strings.ReplaceAll(plain(byID("favcount")), ",", ""), "%d", &e.Favorites)
	area := byID("cdiv")
	if area == nil || findNode(area, "id", "chd") == nil {
		return Entry{}, "", errors.New("评论区缺失或不完整")
	}
	var items []comment
	for n := range area.Descendants() {
		if attr(n, "class") != "c1" {
			continue
		}
		head, body := findNode(n, "class", "c3"), findNode(n, "class", "c6")
		cid := strings.TrimPrefix(attr(body, "id"), "comment_")
		if head == nil || cid == "" || cid == attr(body, "id") {
			return Entry{}, "", errors.New("评论格式变化")
		}
		if cid == "0" {
			continue
		} // uploader description
		m := comment{ID: cid, Text: plain(body)}
		for a := range head.Descendants() {
			u, err := url.Parse(attr(a, "href"))
			if err == nil && u.Host == "forums.e-hentai.org" && u.Query().Get("showuser") != "" {
				m.User = u.Query().Get("showuser")
				break
			}
		}
		if d := postDate.FindStringSubmatch(plain(head)); d != nil {
			m.Date, _ = time.Parse("2 January 2006, 15:04", d[1])
		}
		items = append(items, m)
	}
	e.Counts = summarize(items, now)
	return e, "", nil
}

func collectEH(ctx context.Context, client *http.Client, cfg options, now time.Time, base *Results) *Results {
	r := &Results{Time: now, EHentai: true, Entries: []Entry{}, Routes: []string{"E-Hentai · " + ehSearch}, Skip: map[string]int{}}
	seen := map[string]bool{}
	if base != nil {
		r.ExpandedFrom = base.Time.Format("2006-01-02 15:04")
		r.Entries = append(r.Entries, base.Entries...)
		r.Checked = base.Checked
		r.Details = base.Details
		r.Routes = append(append([]string{}, base.Routes...), r.Routes...)
		for reason, count := range base.Skip {
			r.Skip[reason] = count
		}
		for _, e := range base.Entries {
			seen[e.ID] = true
		}
	}
	get := func(path string) (*html.Node, error) {
		if r.Requests >= cfg.MaxRequests {
			return nil, errors.New("已达到请求上限")
		}
		if r.Requests > 0 && waitFor(ctx, cfg.Gap) != nil {
			return nil, ctx.Err()
		}
		req, err := http.NewRequestWithContext(ctx, "GET", ehHost+path, nil)
		if err != nil {
			return nil, err
		}
		r.Requests++
		resp, err := client.Do(req)
		if err != nil {
			return nil, err
		}
		defer resp.Body.Close()
		if resp.StatusCode != 200 {
			return nil, fmt.Errorf("E-Hentai HTTP %d，已停止读取", resp.StatusCode)
		}
		reader := &io.LimitedReader{R: resp.Body, N: 6 << 20}
		doc, err := html.Parse(reader)
		if reader.N == 0 {
			return nil, errors.New("页面过大")
		}
		return doc, err
	}
	next := [2]string{}
	done := [2]bool{false, !cfg.Popular}
	refresh := map[string]int{}
	for i, e := range r.Entries {
		if cfg.Popular && (!e.PopularityChecked || e.Favorites >= ehHot && e.CrossCheck == "未查同作者") {
			refresh[e.ID] = i
		}
	}
	refreshed := 0
	start := len(r.Entries)
	malformed := 0
	for page := 1; page <= cfg.Listing; page++ {
		var feeds [2][]string
		for i := range feeds {
			if done[i] {
				continue
			}
			query := url.Values{"f_search": {ehSearch}, "f_cats": {"1017"}}
			if i == 1 {
				query.Set("advsearch", "1")
				query.Set("f_srdd", "4")
			}
			if next[i] != "" {
				query.Set("next", next[i])
			}
			doc, err := get("/?" + query.Encode())
			if err != nil {
				r.Stop = err.Error()
				return r
			}
			paths, cursor, err := ehListing(doc)
			if err != nil {
				r.Stop = err.Error()
				return r
			}
			feeds[i] = paths
			done[i] = cursor == "" || cursor == next[i]
			next[i] = cursor
		}
		var paths []string
		for j := 0; j < max(len(feeds[0]), len(feeds[1])); j++ {
			for _, i := range []int{1, 0} {
				if j < len(feeds[i]) {
					paths = append(paths, feeds[i][j])
				}
			}
		}
		for _, path := range paths {
			id := "eh:" + strings.TrimSuffix(strings.TrimPrefix(path, "/g/"), "/")
			idx, recheck := refresh[id]
			if seen[id] && (!recheck || refreshed >= max(1, cfg.Books/3)) {
				continue
			}
			if recheck {
				delete(refresh, id)
				refreshed++
			}
			seen[id] = true
			r.Checked++
			fmt.Printf("E-Hentai 第 %d 页，读取画廊 %s\n", page, strings.Split(id, "/")[0])
			doc, err := get(path + "?hc=1")
			if err != nil {
				r.Stop = err.Error()
				return r
			}
			r.Details++
			e, reason, err := ehEntry(doc, id, now)
			if err != nil {
				malformed++
				if malformed >= 2 {
					r.Stop = err.Error()
					return r
				}
				r.Warnings = append(r.Warnings, strings.Split(id, "/")[0]+" "+err.Error()+"，下次更新重试")
				continue
			}
			malformed = 0
			if reason != "" {
				r.Skip[reason]++
				continue
			}
			if cfg.Popular && e.Favorites >= ehHot && e.Leads == 0 && e.Doing == 0 {
				state, checkErr := checkEHChinese(get, e.Title, plain(findNode(doc, "id", "gn")))
				e.CrossCheck = state
				if checkErr != nil {
					r.Stop = checkErr.Error()
				}
			}
			if recheck {
				r.Entries[idx] = e
			} else {
				r.Entries = append(r.Entries, e)
			}
			if r.Stop != "" || len(r.Entries)-start+refreshed >= cfg.Books {
				return r
			}
		}
		if done[0] && done[1] {
			break
		}
	}
	return r
}

func (e Entry) Gallery() string {
	if !strings.HasPrefix(e.ID, "eh:") {
		return ""
	}
	path := "/g/" + strings.TrimPrefix(e.ID, "eh:") + "/"
	if !galleryPath.MatchString(path) {
		return ""
	}
	return ehHost + path
}

// A title search can find candidates, never prove that no translation exists.
func checkEHChinese(get func(string) (*html.Node, error), titles ...string) (string, error) {
	checked := map[string]bool{}
	for _, title := range titles {
		term := strings.TrimSpace(bracket.ReplaceAllString(title, " "))
		term = strings.Join(strings.Fields(strings.ReplaceAll(term, "\"", " ")), " ")
		if checked[term] || len([]rune(term)) < 4 {
			continue
		}
		checked[term] = true
		q := url.Values{"f_search": {"\"" + term + "\" language:chinese$"}}
		doc, err := get("/?" + q.Encode())
		if err != nil {
			return "未查同作者", err
		}
		paths, _, err := ehListing(doc)
		if err != nil {
			return "未查同作者", err
		}
		if len(paths) > 0 {
			return "匹配到中文条目", nil
		}
	}
	if len(checked) == 0 {
		return "标题待核", nil
	}
	return "EH 中文标题未匹配", nil
}
