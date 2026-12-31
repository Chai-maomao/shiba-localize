package main

import (
	"errors"
	"fmt"
	"slices"
	"sort"
	"strings"
	"time"

	pica "github.com/niuhuan/pica-go"
)

// 'source' can be replaced with a fixture. It intentionally exposes no edit,
// post, image-download, private-profile or session-management operations.
type source interface {
	Comics(category, tag, author, creatorID, team, sort string, page int) (*pica.ComicsPage, error)
	ComicInfo(id string) (*pica.ComicInfo, error)
	ComicCommentsPage(id string, page int) (*pica.CommentsPage, error)
	CommentChildren(id string, page int) (*pica.CommentChildrenPage, error)
}
type options struct {
	Popular                                                                 bool
	Books, Listing, Comments, Children, MaxRequests, Min, CheckTranslations int
	Gap                                                                     time.Duration
	RawCategory, TopicCategory                                              string
	Explicit                                                                []string
	Resuming                                                                bool
	Expand                                                                  *Results
}

func defaultOptions() options {
	return options{Books: 18, Listing: 2, Comments: 3, Children: 3, MaxRequests: 110, Min: 3, CheckTranslations: 5, Gap: 1500 * time.Millisecond}
}
func note(m pica.CommentBase, parent string) comment {
	return comment{ID: m.Id, User: m.User.Id, Text: m.Content, Date: m.CreatedAt, Parent: parent, Likes: m.LikesCount, Hidden: m.Hide}
}
func scanWork(c source, cfg options, work Work, now time.Time) (Entry, error) {
	row := Entry{Work: work, CrossCheck: "未查同作者", SampledAt: now.Format("2006-01-02 15:04")}
	var items []comment
	type task struct {
		id string
		p  int
	}
	var queue []task
	queued := map[string]bool{}
	finish := func(err error) (Entry, error) {
		row.Counts = summarize(items, now)
		row.FinishedReplies = len(queue) == 0 && err == nil
		if err != nil {
			row.Note = "只统计了已经读到的评论"
		}
		return row, err
	}
	for n := 1; n <= cfg.Comments; n++ {
		page, e := c.ComicCommentsPage(work.ID, n)
		if e != nil || page == nil {
			return finish(fmt.Errorf("主评论第 %d 页 · %s", n, detailOf(e)))
		}
		if (page.Page > 0 && page.Page != n) || (len(page.Docs) == 0 && (n < page.Pages || n == 1 && page.Total > 0)) {
			return finish(errors.New("主评论分页不一致"))
		}
		row.MainPages++
		row.AvailablePages = page.Pages
		if row.AvailablePages == 0 && len(page.Docs) == 0 && page.Total == 0 {
			row.AvailablePages = 1
		}
		for _, m := range page.Docs {
			if m.Hide {
				continue
			}
			if m.Comic != "" && m.Comic != work.ID {
				continue
			}
			items = append(items, note(m.CommentBase, ""))
			if m.CommentsCount > 0 && validID.MatchString(m.Id) && !queued[m.Id] {
				queued[m.Id] = true
				row.ReplyThreads++
				queue = append(queue, task{m.Id, 1})
			}
		}
		if n >= page.Pages && page.Pages > 0 || len(page.Docs) == 0 || (page.Total > 0 && page.Limit > 0 && n*page.Limit >= page.Total) {
			row.FinishedMain = true
			break
		}
		if page.Pages == 0 && page.Total == 0 {
			break
		}
	}
	// Spend a limited reply budget on translation threads first, then sample
	// remaining threads round-robin. Attachments are never opened.
	priority := map[string]int{}
	for _, m := range items {
		if classify(m.Text, false) == request {
			priority[m.ID] = 1
		}
	}
	sort.SliceStable(queue, func(i, j int) bool { return priority[queue[i].id] > priority[queue[j].id] })
	for len(queue) > 0 && row.ReplyPages < cfg.Children {
		task := queue[0]
		queue = queue[1:]
		pg, err := c.CommentChildren(task.id, task.p)
		if err != nil || pg == nil || (pg.Page > 0 && task.p != pg.Page) || len(pg.Docs) == 0 && (task.p < pg.Pages || task.p == 1 && pg.Total > 0) {
			return finish(fmt.Errorf("回复第 %d 页 · %s", task.p, detailOf(err)))
		}
		row.ReplyPages++
		if task.p == 1 {
			row.ReplyThreadsRead++
		}
		for _, m := range pg.Docs {
			if m.Hide || m.Parent != "" && m.Parent != task.id || m.Comic != "" && m.Comic != work.ID {
				continue
			}
			items = append(items, note(m.CommentBase, task.id))
		}
		if task.p < pg.Pages || pg.Pages == 0 && pg.Limit > 0 && pg.Total > task.p*pg.Limit {
			task.p++
			queue = append(queue, task)
		}
	}
	return finish(nil)
}

const noWorks = "本批没有可统计的作品，请查看采样记录"

type route struct{ cat, tag, sort string }

func makeRoutes(cats []string, cfg options) []route {
	var topics []string
	var r string
	for _, v := range cats {
		if topicLabel(v) && !slices.Contains(topics, v) {
			topics = append(topics, v)
		}
		if isRaw(v) && r == "" {
			r = v
		}
	}
	if cfg.TopicCategory != "" {
		topics = []string{cfg.TopicCategory}
	}
	if cfg.RawCategory != "" {
		r = cfg.RawCategory
	}
	if topic.ID == "all" {
		if r != "" {
			return []route{{r, "", pica.SortLikeMost}, {r, "", pica.SortTimeNewest}}
		}
		return []route{{"", "生肉", pica.SortLikeMost}, {"", "生肉", pica.SortTimeNewest}}
	}
	var out []route
	for _, y := range topics {
		out = append(out, route{y, "生肉", pica.SortLikeMost})
	}
	if r != "" {
		out = append(out, route{r, topic.Tag, pica.SortLikeMost})
	}
	for _, y := range topics {
		out = append(out, route{y, "", pica.SortTimeNewest})
	}
	if r != "" {
		out = append(out, route{r, "", pica.SortTimeNewest})
	}
	if len(topics) == 0 && r == "" {
		out = append(out, route{"", topic.Tag, pica.SortLikeMost}, route{"", "生肉", pica.SortTimeNewest})
	}
	return out
}
func collect(c source, cats []string, cfg options, now time.Time, progress func(string)) *Results {
	res := &Results{Time: now, Entries: []Entry{}, Skip: map[string]int{}, Min: cfg.Min, excluded: map[string]bool{}}
	warn := func(v string) { res.Warnings = append(res.Warnings, v); progress(v) }
	halted := func() bool {
		if cause := stopped(c); cause != nil {
			res.Stop = cause.Error()
			return true
		}
		return false
	}
	likes := map[string]int{}
	var candidates []pica.ComicSimple
	seen := map[string]bool{}
	translatedKeys := map[string]bool{}
	recordCN := func(x pica.ComicSimple) {
		if k := editionKey(x); k != "" {
			translatedKeys[k] = true
		}
	}
	consider := func(x pica.ComicSimple) {
		likes[x.Id] = max(likes[x.Id], x.LikesCount)
		if !validID.MatchString(x.Id) || seen[x.Id] {
			return
		}
		seen[x.Id] = true
		res.Checked++
		y, raw, z, _, f := flags(x, nil, "")
		if z {
			res.Skip["中文标记"]++
			recordCN(x)
			return
		}
		if f {
			res.Skip["其他语言或无字"]++
			return
		}
		if !y && !raw {
			res.Skip["列表未见目标分类"]++
			return
		}
		candidates = append(candidates, x)
	}
	interrupted := false
	if len(cfg.Explicit) > 0 {
		for _, id := range cfg.Explicit {
			if !seen[id] && validID.MatchString(id) {
				seen[id] = true
				res.Checked++
				candidates = append(candidates, pica.ComicSimple{Id: id})
			}
		}
		res.Routes = []string{"指定作品 ID"}
	} else {
		routes := makeRoutes(cats, cfg)
		if cfg.Popular {
			for _, r := range routes {
				if r.sort == pica.SortTimeNewest && r.cat != "" && r.tag == "" {
					hot := route{r.cat, "", pica.SortLikeMost}
					if !slices.Contains(routes, hot) {
						routes = append(routes, hot)
					}
				}
			}
		}
		if cfg.Expand != nil {
			routes = extendRoutes(routes)
		}
		done := map[route]bool{}
		for n := 1; n <= cfg.Listing && !interrupted; n++ {
			for _, r := range routes {
				if done[r] {
					continue
				}
				list, err := c.Comics(r.cat, r.tag, "", "", "", r.sort, n)
				label := strings.Trim(strings.Join([]string{r.cat, r.tag}, " + "), " +")
				if r.sort == pica.SortLikeMost {
					label += " · 高赞"
				} else if r.sort == pica.SortViveMost {
					label += " · 浏览"
				} else if r.sort == pica.SortTimeNewest {
					label += " · 最近"
				}
				if err != nil || list == nil || list.Page > 0 && list.Page != n {
					if halted() {
						interrupted = true
						break
					}
					done[r] = true
					warn(fmt.Sprintf("%s · 列表第 %d 页未取得，%s", label, n, detailOf(err)))
					continue
				}
				res.Routes = append(res.Routes, fmt.Sprintf("%s · 第 %d 页（%d 条）", label, n, len(list.Docs)))
				for _, x := range list.Docs {
					consider(x)
				}
				if list.Pages <= n || len(list.Docs) == 0 {
					done[r] = true
				}
			}
		}
		// Favor items with both labels and positive RAW evidence, then popularity.
		priority := func(x pica.ComicSimple) int {
			y, raw, _, d, _ := flags(x, nil, "")
			p := 0
			if cfg.Popular && x.LikesCount >= pikaHot && raw && y {
				p += 8
			}
			if y {
				p += 6
			}
			if raw {
				p += 4
			}
			if hasKana(x.Title) {
				p += 1
			}
			if d {
				p++
			}
			return p
		}
		sort.SliceStable(candidates, func(i, j int) bool {
			a, b := candidates[i], candidates[j]
			if priority(a) != priority(b) {
				return priority(a) > priority(b)
			}
			return a.LikesCount > b.LikesCount
		})
	}
	if cfg.Expand != nil {
		candidates = expandedCandidates(cfg, res, seen, candidates)
	}
	if cfg.Expand != nil && cfg.Listing == 0 {
		res.Routes = append(res.Routes, "仅复查已有样本，未采集新列表")
		progress(fmt.Sprintf("本次从 %d 部中复查 %d 部评论，另核对未查的作者", res.Checked, len(candidates)))
	} else {
		progress(fmt.Sprintf("扫描 %d 个不同条目，保留 %d 个候选，准备核对标签和评论", res.Checked, len(candidates)))
	}
	if len(cfg.Explicit) > 0 {
		cfg.Books = min(cfg.Books, len(candidates))
	}
	details := map[string]pica.ComicSimple{}
	detailFails, mainFails, targets := 0, 0, 0
	var pausedReason string
	for i, x := range candidates {
		if interrupted || targets >= cfg.Books || i >= cfg.Books*4 {
			break
		}
		info, err := c.ComicInfo(x.Id)
		if err != nil || info == nil || info.Id != x.Id || info.Title == "" {
			if halted() {
				interrupted = true
				break
			}
			detailFails++
			res.Skip["详情未读"]++
			warn(fmt.Sprintf("第 %d 个候选的详情未取得，%s", i+1, detailOf(err)))
			if detailFails >= 3 {
				res.Stop = "连续 3 次未读到有效详情"
				interrupted = true
				break
			}
			continue
		}
		detailFails = 0
		res.Details++
		work, exclude := identify(info)
		work.Likes = max(work.Likes, likes[x.Id])
		if exclude != "" {
			res.Skip[exclude]++
			res.excluded[x.Id] = true
			if exclude == "中文标记" {
				recordCN(info.ComicSimple)
			}
			continue
		}
		targets++
		progress(fmt.Sprintf("核对候选 %02d/%02d · %d 页 · 详情显示 %d 条评论", targets, cfg.Books, work.Pages, info.CommentsCount))
		if pausedReason != "" {
			res.Pending = append(res.Pending, PendingWork{work, info.CommentsCount, pausedReason, false})
			continue
		}
		e, err := scanWork(c, cfg, work, now)
		if err == nil && e.Read == 0 && info.CommentsCount > 0 {
			err = errors.New("详情显示有评论，但未取得可读内容")
			e.MainPages = 0
		}
		if e.MainPages > 0 {
			mainFails = 0
			details[work.ID] = info.ComicSimple
			res.Entries = append(res.Entries, e)
			progress(fmt.Sprintf("%02d  读到 %d 条评论及回复，明确求译 %d 人，附议 %d 人", len(res.Entries), e.Read, e.Strong, e.Agree))
		}
		if err != nil {
			reason := err.Error()
			if halted() {
				interrupted = true
				reason = res.Stop
			}
			res.Pending = append(res.Pending, PendingWork{work, info.CommentsCount, reason, e.MainPages > 0})
			progress("  已记入待补采 · " + reason)
			if interrupted {
				break
			}
			if e.MainPages == 0 && !strings.Contains(reason, "HTTP 404") && !strings.Contains(reason, "HTTP 410") {
				mainFails++
				if mainFails >= 3 {
					pausedReason = "连续 3 部主评论不可用，暂停读评论"
					if cfg.Resuming {
						warn(pausedReason + "，沿用其余候选资料")
						break
					}
					warn(pausedReason + "，继续保留符合标签的候选")
				}
			}
		}
	}
	if !interrupted && len(res.Entries) == 0 {
		if len(res.Pending) > 0 {
			res.Stop = "主评论未取得，求译人数未知"
		} else {
			res.Stop = noWorks
		}
	}
	if cfg.Expand != nil {
		combineExpansion(cfg.Expand, res, cfg.Min)
		for i, e := range res.Entries {
			if n, ok := likes[e.ID]; ok && n > 0 {
				res.Entries[i].Likes = n
				res.Entries[i].PopularityChecked = true
			}
		}
		// Making the metadata of carried rows available here lets the second
		// pass finish earlier author checks without re-reading the comments.
		for _, e := range res.Entries {
			if _, ok := details[e.ID]; !ok {
				details[e.ID] = pica.ComicSimple{Id: e.ID, Title: e.Title, Author: e.Author}
			}
		}
	}
	for i, e := range res.Entries {
		if translatedKeys[editionKey(details[e.ID])] {
			res.Entries[i].CrossCheck = "匹配到中文条目"
		}
	}
	order(res.Entries, cfg.Min)
	// The second pass is optional and read-only. Failure never promotes a row.
	checkedAuthors := map[string]bool{}
	for i, e := range res.Entries {
		if interrupted {
			break
		}
		k := editionKey(details[e.ID])
		if k == "" || (e.Strong == 0 && e.Likes < pikaHot) || translatedKeys[k] || (e.CrossCheck != "" && e.CrossCheck != "未查同作者") {
			continue
		}
		if !checkedAuthors[e.Author] {
			if len(checkedAuthors) >= cfg.CheckTranslations {
				continue
			}
			list, err := c.Comics("", "", e.Author, "", "", pica.SortTimeNewest, 1)
			if err != nil || list == nil {
				if !halted() {
					warn("同作者中文条目核对未完成 · " + detailOf(err))
				}
				break
			}
			checkedAuthors[e.Author] = true
			for _, s := range list.Docs {
				_, _, z, _, _ := flags(s, nil, "")
				if z {
					recordCN(s)
				}
			}
		}
		res.Entries[i].CrossCheck = "同作者首页未匹配"
	}
	for i, e := range res.Entries {
		if translatedKeys[editionKey(details[e.ID])] {
			res.Entries[i].CrossCheck = "匹配到中文条目"
		}
	}
	order(res.Entries, cfg.Min)
	return res
}
