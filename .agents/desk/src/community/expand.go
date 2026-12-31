package main

import (
	"errors"
	"fmt"
	"time"

	pica "github.com/niuhuan/pica-go"
)

// An expansion is still bounded by the ordinary per-run read limits.
// Already sampled works are not allowed to crowd out new ones on repeated runs.
func checkExpansion(r *Results) error {
	if r.EHentai {
		return errors.New("含 E-Hentai 的榜单请用 9 追加作品")
	}
	if len(r.Pending) > 0 && !r.Demo && r.Requests > 0 {
		return errors.New("还有请求失败的作品，请先用 6 补采")
	}
	if r.Demo || r.Requests <= 0 || len(r.Entries) == 0 {
		return errors.New("扩样需要一份已经读到评论的在线汇总")
	}
	seen := map[string]bool{}
	for _, e := range r.Entries {
		if e.Imported || !validID.MatchString(e.ID) || seen[e.ID] {
			return errors.New("原批次含有无效或重复作品，未发起请求")
		}
		seen[e.ID] = true
	}
	return nil
}
func extendRoutes(routes []route) []route {
	more := append([]route(nil), routes...)
	for _, r := range routes {
		// Also sample a different ordering of the selected topic tag in the RAW category.
		if isRaw(r.cat) && topicLabel(r.tag) {
			more = append(more, route{r.cat, r.tag, pica.SortViveMost}, route{r.cat, r.tag, pica.SortTimeNewest})
		}
	}
	return more
}

func expandedCandidates(cfg options, res *Results, seen map[string]bool, found []pica.ComicSimple) []pica.ComicSimple {
	prior := cfg.Expand
	var first []pica.ComicSimple
	existing := map[string]bool{}
	addNew := found[:0]
	for _, e := range prior.Entries {
		existing[e.ID] = true
		if !seen[e.ID] {
			res.Checked++
		}
		if !e.FinishedMain && e.MainPages < cfg.Comments || !e.FinishedReplies && e.ReplyPages < cfg.Children {
			first = append(first, pica.ComicSimple{Id: e.ID})
		} else {
			res.Skip["沿用已有统计"]++
		}
	}
	for _, x := range found {
		if !existing[x.Id] {
			addNew = append(addNew, x)
		}
	}
	if len(first) > 0 {
		res.Routes = append(res.Routes, fmt.Sprintf("优先复查 %d 部仍有未读页的作品", len(first)))
	}
	return append(first, addNew...)
}

func combineExpansion(old, fresh *Results, min int) {
	fresh.ExpandedFrom = old.Time.Format(time.RFC3339)
	active := map[string]int{}
	pending := map[string]int{}
	for i, e := range fresh.Entries {
		active[e.ID] = i
	}
	for i, p := range fresh.Pending {
		pending[p.ID] = i
	}
	for _, e := range old.Entries {
		if e.SampledAt == "" {
			e.SampledAt = old.Time.Format("2006-01-02 15:04")
		}
		if fresh.excluded[e.ID] {
			continue
		}
		if pos, p := pending[e.ID]; p {
			fresh.Pending[pos].Partial = true
		}
		if idx, ok := active[e.ID]; ok {
			cur := &fresh.Entries[idx]
			if e.CrossCheck == "匹配到中文条目" || cur.CrossCheck == "未查同作者" {
				cur.CrossCheck = e.CrossCheck
			}
			if cur.Read < e.Read && (!cur.FinishedMain || !cur.FinishedReplies) {
				*cur = e
				cur.Note = "重读未覆盖原有样本，保留上次统计"
			}
			continue
		}
		if _, p := pending[e.ID]; p {
			e.Note = "本轮重读未完成，保留上次统计"
		}
		fresh.Entries = append(fresh.Entries, e)
	}
	if len(fresh.Entries) > 0 && fresh.Stop == noWorks && len(fresh.Warnings) == 0 {
		fresh.Stop = ""
		fresh.Routes = append(fresh.Routes, "本轮没有新增作品，沿用已读样本")
	}
	order(fresh.Entries, min)
}
