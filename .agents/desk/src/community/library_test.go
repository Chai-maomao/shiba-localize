package main

import (
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"testing"
	"time"
)

func init() { libraryLockName += "Test-" + strconv.Itoa(os.Getpid()) }

func TestLibraryMigration(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	for i, rows := range [][]Entry{
		{{Work: Work{ID: "p1"}}},
		{{Work: Work{ID: "p1"}, Counts: Counts{Read: 5}}, {Work: Work{ID: "eh:1/0123456789"}}},
		{},
	} {
		r := &Results{Entries: rows, Time: now.Add(time.Duration(i) * time.Minute), Requests: 1, EHentai: i == 1}
		if err := writeResults(r, 3, filepath.Join(dir, r.Time.Format("20060102-150405.000"))); err != nil {
			t.Fatal(err)
		}
	}
	if err := runLibrary(t.Context(), dir, "init", defaultOptions()); err != nil {
		t.Fatal(err)
	}
	db, err := loadLibrary(dir)
	if err != nil || len(db.EH.Entries) != 1 || len(db.Pika.Entries) != 1 || db.Pika.Entries[0].Read != 5 {
		t.Fatal(db, err)
	}
	db.EH.Entries[0].Read = 10
	if err = db.save(dir); err != nil {
		t.Fatal(err)
	}
	if err = runLibrary(t.Context(), dir, "view", defaultOptions()); err != nil {
		t.Fatal(err)
	}
	db, err = loadLibrary(dir)
	if err != nil || db.EH.Entries[0].Read != 10 || db.Pika.Entries[0].Read != 5 {
		t.Fatal(err)
	}
	files, _ := filepath.Glob(filepath.Join(dir, "*.json"))
	h, _ := os.ReadFile(filepath.Join(dir, "求汉化榜.html"))
	if len(files) != 1 || strings.Count(string(h), "<article ") != 2 {
		t.Fatal("unexpected output")
	}
}
func TestLibraryPreservesInvalidFile(t *testing.T) {
	dir := t.TempDir()
	file := filepath.Join(dir, "汇总.json")
	os.WriteFile(file, []byte("{"), 0600)
	if err := runLibrary(t.Context(), dir, "init", defaultOptions()); err == nil {
		t.Fatal("accepted invalid file")
	}
	data, _ := os.ReadFile(file)
	if string(data) != "{" {
		t.Fatal("overwrote invalid file")
	}
}
