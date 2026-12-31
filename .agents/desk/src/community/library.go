package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"golang.org/x/sys/windows"
)

type libraryData struct {
	EH   *Results
	Pika *Results
}

func emptySite(eh bool) *Results {
	return &Results{EHentai: eh, Entries: []Entry{}, Min: 3, Skip: map[string]int{}}
}

func loadLibrary(dir string) (*libraryData, error) {
	data, err := os.ReadFile(filepath.Join(dir, "汇总.json"))
	if err == nil {
		var db libraryData
		if err = json.Unmarshal(data, &db); err != nil || db.EH == nil || db.Pika == nil || !db.EH.EHentai || db.Pika.EHentai || db.EH.Entries == nil || db.Pika.Entries == nil {
			return nil, errors.New("汇总.json 格式异常，已停止以保护原数据")
		}
		return &db, nil
	}
	if !os.IsNotExist(err) {
		return nil, err
	}
	db := &libraryData{emptySite(true), emptySite(false)}
	dirs, err := os.ReadDir(dir)
	if err != nil {
		return nil, err
	}
	var history []*Results
	for _, d := range dirs {
		if !d.IsDir() {
			continue
		}
		if _, err := time.Parse("20060102-150405.000", d.Name()); err != nil {
			continue
		}
		r, err := readReport(filepath.Join(dir, d.Name(), "汇总.json"))
		if err == nil && !r.Demo && r.Requests > 0 && (len(r.Entries) > 0 || len(r.Pending) > 0) {
			history = append(history, r)
		}
	}
	sort.SliceStable(history, func(i, j int) bool { return history[i].Time.Before(history[j].Time) })
	for _, r := range history {
		for _, site := range []*Results{db.EH, db.Pika} {
			if site.EHentai && !r.EHentai {
				continue
			}
			rows := map[string]int{}
			for i, e := range site.Entries {
				rows[e.ID] = i
			}
			changed := false
			for _, e := range r.Entries {
				if e.Imported || (e.Gallery() != "") != site.EHentai || !site.EHentai && !validID.MatchString(e.ID) {
					continue
				}
				changed = true
				if e.SampledAt == "" {
					e.SampledAt = r.Time.Format("2006-01-02 15:04")
				}
				if i, ok := rows[e.ID]; ok {
					if e.Read >= site.Entries[i].Read || e.FinishedMain && e.FinishedReplies {
						site.Entries[i] = e
					}
				} else {
					rows[e.ID] = len(site.Entries)
					site.Entries = append(site.Entries, e)
				}
			}
			if !site.EHentai && !r.EHentai {
				site.Pending = r.Pending
				changed = true
			}
			if changed {
				site.Time = r.Time
				site.Requests = r.Requests
				site.Checked = max(r.Checked, len(site.Entries))
				site.Details = r.Details
				if site.EHentai == r.EHentai {
					site.Stop = r.Stop
					site.Warnings = r.Warnings
					site.Routes = r.Routes
					site.Skip = r.Skip
				}
			}
		}
	}
	return db, nil
}

func replaceFile(path string, data []byte) error {
	f, err := os.CreateTemp(filepath.Dir(path), ".pica-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(data)
	if err == nil {
		err = f.Sync()
	}
	if closeErr := f.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	return os.Rename(f.Name(), path)
}

func (db *libraryData) combined() *Results {
	r := emptySite(len(db.EH.Entries) > 0)
	for _, s := range []*Results{db.EH, db.Pika} {
		if s.Time.After(r.Time) {
			r.Time = s.Time
		}
		r.Entries = append(r.Entries, s.Entries...)
		r.Pending = append(r.Pending, s.Pending...)
		r.Checked += s.Checked
		r.Requests += s.Requests
		r.Details += s.Details
		r.Retries += s.Retries
		name := "哔咔"
		if s.EHentai {
			name = "E-Hentai"
		}
		if !s.Time.IsZero() {
			r.Routes = append(r.Routes, fmt.Sprintf("%s　%s　%d 部", name, s.Time.Format("2006-01-02 15:04"), len(s.Entries)))
		}
		if s.Stop != "" {
			r.Warnings = append(r.Warnings, name+"　"+s.Stop)
		}
		for _, w := range s.Warnings {
			r.Warnings = append(r.Warnings, name+"　"+w)
		}
		for k, n := range s.Skip {
			r.Skip[name+"　"+k] = n
		}
	}
	if r.Time.IsZero() {
		r.Time = time.Now()
	}
	order(r.Entries, r.Min)
	return r
}

func (db *libraryData) save(dir string) error {
	data, err := json.MarshalIndent(db, "", "  ")
	if err != nil {
		return err
	}
	if err = replaceFile(filepath.Join(dir, "汇总.json"), data); err != nil {
		return err
	}
	return db.render(dir)
}
func (db *libraryData) render(dir string) error {
	r := db.combined()
	h, err := exportHTML(r, r.Min)
	if err != nil {
		return err
	}
	return replaceFile(filepath.Join(dir, "求汉化榜.html"), h)
}

func updatePika(ctx context.Context, old *Results, cfg options) (*Results, error) {
	cfg.Listing = 4
	cfg.Comments = 10
	cfg.Children = 30
	cfg.MaxRequests = 220
	cfg.CheckTranslations = 12
	var prior *Results
	if len(old.Pending) > 0 {
		ids, err := pendingIDs(old)
		if err != nil {
			return nil, err
		}
		cfg.Explicit = ids[:min(len(ids), cfg.Books)]
		cfg.Resuming = true
		prior = old
		fmt.Printf("优先补采 %d 部哔咔作品\n", len(cfg.Explicit))
	} else if len(old.Entries) > 0 {
		if err := checkExpansion(old); err != nil {
			return nil, err
		}
		cfg.Expand = old
	}
	return fetchPika(ctx, cfg, time.Now(), prior)
}

var libraryLockName = "Local\\CommunityBoardLibraryUpdate"

func runLibrary(ctx context.Context, dir, site string, cfg options) error {
	if site != "init" && site != "both" && site != "view" && site != "pika" && site != "eh" {
		return errors.New("来源无效")
	}
	name, _ := windows.UTF16PtrFromString(libraryLockName)
	lock, err := windows.CreateMutex(nil, false, name)
	if lock != 0 {
		defer windows.CloseHandle(lock)
	}
	if err != nil {
		return errors.New("另一窗口正在更新，请稍后重试")
	}
	if err = os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	db, err := loadLibrary(dir)
	if err != nil {
		return err
	}
	cfg.Popular = true
	var problems []string
	for _, key := range []string{"eh", "pika"} {
		if site != "both" && key != site {
			continue
		}
		if ctx.Err() != nil {
			break
		}
		var fresh *Results
		if key == "eh" {
			client := &http.Client{Timeout: 25 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
			var old *Results
			if len(db.EH.Entries) > 0 {
				old = db.EH
			}
			ehCfg := cfg
			ehCfg.Listing = 6
			fresh = collectEH(ctx, client, ehCfg, time.Now(), old)
			fresh.Routes = []string{"E-Hentai " + ehSearch, "高评分与最新发布交替读取"}
		} else {
			fresh, err = updatePika(ctx, db.Pika, cfg)
		}
		if err != nil {
			problems = append(problems, err.Error())
			continue
		}
		if fresh.Stop != "" {
			problems = append(problems, key+" "+fresh.Stop)
		}
		if len(fresh.Entries) == 0 && len(fresh.Pending) == 0 {
			continue
		}
		fresh.Min = 3
		order(fresh.Entries, 3)
		if key == "eh" {
			db.EH = fresh
		} else {
			db.Pika = fresh
		}
		if site == "both" && key == "eh" {
			if err = db.save(dir); err != nil {
				return err
			}
		}
	}
	if _, stat := os.Stat(filepath.Join(dir, "汇总.json")); site != "init" && site != "view" || os.IsNotExist(stat) {
		if err = db.save(dir); err != nil {
			return err
		}
	} else if site == "view" {
		if err = db.render(dir); err != nil {
			return err
		}
	}
	fmt.Printf("EH %d 部　哔咔 %d 部\n", len(db.EH.Entries), len(db.Pika.Entries))
	if len(problems) > 0 {
		return errors.New(strings.Join(problems, "，"))
	}
	return nil
}

func previewFile(path, dir string) error {
	r, err := readReport(path)
	if err != nil {
		if filepath.Base(path) == "汇总.json" {
			data, e := os.ReadFile(path)
			var db libraryData
			if e == nil && json.Unmarshal(data, &db) == nil && db.EH != nil && db.Pika != nil {
				r = db.combined()
				err = nil
			}
		} else {
			r, err = importFile(path, time.Now())
		}
	}
	if err != nil {
		return err
	}
	if len(r.Entries) == 0 && len(r.Pending) == 0 {
		return errors.New("文件中没有可显示的作品")
	}
	if err = os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	h, err := exportHTML(r, max(r.Min, 3))
	if err != nil {
		return err
	}
	return replaceFile(filepath.Join(dir, "导入预览.html"), h)
}
