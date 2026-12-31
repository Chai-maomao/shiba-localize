package main

import (
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

func readReport(file string) (*Results, error) {
	f, err := os.Open(file)
	if err != nil {
		return nil, errors.New("汇总文件无法打开")
	}
	defer f.Close()
	if info, err := f.Stat(); err != nil || !info.Mode().IsRegular() || info.Size() > 16<<20 {
		return nil, errors.New("汇总文件无效或过大")
	}
	var v Results
	dec := json.NewDecoder(io.LimitReader(f, 16<<20))
	dec.DisallowUnknownFields()
	if err := dec.Decode(&v); err != nil || v.Time.IsZero() || v.Entries == nil || dec.Decode(&struct{}{}) != io.EOF {
		return nil, errors.New("需要本工具生成的完整汇总 JSON")
	}
	return &v, nil
}
func latestReport(root string) (string, error) { return latestForUse(root, false) }
func latestForUse(root string, expand bool) (string, error) {
	dirs, err := os.ReadDir(root)
	if err == nil {
		for i := len(dirs) - 1; i >= 0; i-- {
			d := dirs[i]
			if !d.IsDir() || d.Type()&os.ModeSymlink != 0 {
				continue
			}
			if _, e := time.Parse("20060102-150405.000", d.Name()); e != nil {
				continue
			}
			p := filepath.Join(root, d.Name(), "汇总.json")
			info, e := os.Lstat(p)
			if e != nil || !info.Mode().IsRegular() {
				continue
			}
			v, e := readReport(p)
			if e == nil && !v.EHentai && !v.Demo && v.Requests > 0 {
				if expand {
					if err := checkExpansion(v); err != nil {
						return "", err
					}
					return p, nil
				}
				if len(v.Pending) == 0 {
					return "", errors.New("最近一轮没有待补采清单。旧版空榜请先选 5，其他未完成批次可拖入汇总文件")
				}
				return p, nil
			}
		}
	}
	if expand {
		return "", errors.New("没有找到可扩样的在线汇总。请先选 5")
	}
	return "", errors.New("没有找到可补采的在线汇总。请先选 5")
}
func pendingIDs(r *Results) ([]string, error) {
	if r.EHentai || r.Demo || r.Requests <= 0 || len(r.Pending) == 0 || len(r.Pending) > 50 {
		return nil, errors.New("这份汇总没有可补采的在线作品。旧版空榜请重新选 5")
	}
	ids := make([]string, 0, len(r.Pending))
	seen := map[string]bool{}
	for _, p := range r.Pending {
		if !validID.MatchString(p.ID) || seen[p.ID] || strings.HasPrefix(p.ID, "demo-") {
			return nil, errors.New("待补采 ID 异常，已取消本次读取")
		}
		seen[p.ID] = true
		ids = append(ids, p.ID)
	}
	return ids, nil
}

// Keep complete earlier rows untouched. A re-read is a new sample of one work,
// never an addition of anonymized counts (which would double-count people).
func combine(previous, fresh *Results, min int) {
	fresh.ResumeOf = previous.Time.Format(time.RFC3339)
	fresh.Checked = previous.Checked
	fresh.Routes = []string{"补采 " + itoa(len(previous.Pending)) + " 部 · 原批次 " + previous.Time.Format("2006-01-02 15:04")}
	old := map[string]Entry{}
	pending := map[string]PendingWork{}
	for _, p := range previous.Pending {
		pending[p.ID] = p
	}
	for _, e := range previous.Entries {
		if e.SampledAt == "" {
			e.SampledAt = previous.Time.Format("2006-01-02 15:04")
		}
		if _, ok := pending[e.ID]; !ok {
			fresh.Entries = append(fresh.Entries, e)
		} else {
			old[e.ID] = e
		}
	}
	unready := map[string]int{}
	for i, p := range fresh.Pending {
		unready[p.ID] = i
	}
	for i, row := range fresh.Entries {
		if prev, ok := old[row.ID]; ok {
			if prev.Read > row.Read && (!row.FinishedMain || !row.FinishedReplies) {
				row = prev
				row.Note = "本轮仍未读全，保留此前较完整的样本"
			}
			if prev.CrossCheck == "匹配到中文条目" || row.CrossCheck == "未查同作者" {
				row.CrossCheck = prev.CrossCheck
			}
			fresh.Entries[i] = row
			delete(old, row.ID)
		}
		delete(pending, row.ID)
	}
	for _, p := range previous.Pending {
		if _, exists := pending[p.ID]; !exists {
			continue
		}
		if fresh.excluded[p.ID] {
			continue
		}
		if idx, ok := unready[p.ID]; ok {
			if _, has := old[p.ID]; has {
				fresh.Pending[idx].Partial = true
			}
		} else {
			p.Reason = "本轮未读到详情，保留待补采"
			fresh.Pending = append(fresh.Pending, p)
		}
		if prev, ok := old[p.ID]; ok {
			prev.Note = "本轮未读到新样本，保留上次已读部分"
			fresh.Entries = append(fresh.Entries, prev)
		}
	}
	if len(fresh.Pending) > 0 && fresh.Stop == "" {
		fresh.Stop = "部分作品仍待补采"
	}
	order(fresh.Entries, min)
}
