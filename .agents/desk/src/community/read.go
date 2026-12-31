package main

import (
	"errors"
	"fmt"
	"time"

	pica "github.com/niuhuan/pica-go"
)

// Retrying the SDK read gives each attempt its own deadline. Login and write
// operations never enter this function. All attempts count towards the budget.
func readOK[T any](g *guard, stage string, read func() (T, error)) (T, error) {
	var zero T
	for attempt := 0; ; attempt++ {
		if g.stop != nil {
			return zero, g.stop
		}
		if g.root.Err() != nil {
			g.stop = g.root.Err()
			return zero, g.stop
		}
		if g.calls >= g.limit {
			g.stop = errBudget
			return zero, g.stop
		}
		g.lastRead = nil
		value, err := read()
		if g.stop != nil {
			return zero, g.stop
		}
		if g.lastRead == nil {
			if err != nil {
				return zero, &readError{"响应结构异常", false}
			}
			return value, nil
		}
		why := g.lastRead
		if !why.temporary || attempt >= 1 {
			return zero, why
		}
		if g.calls >= g.limit {
			g.stop = errBudget
			return zero, g.stop
		}
		delay := max(time.Until(g.next), 4*time.Second)
		if g.notify != nil {
			g.notify(fmt.Sprintf("%s遇到 %s，等待 %s 后重试一次", stage, why.desc, delay.Round(time.Second)))
		}
		if err := g.pause(delay); err != nil {
			g.stop = err
			return zero, err
		}
		g.retries++
	}
}

type liveSource struct {
	c *pica.Client
	g *guard
}

func (s liveSource) Comics(c, t, a, k, h, o string, n int) (*pica.ComicsPage, error) {
	kind := "列表"
	if a != "" {
		kind = "同作者查重"
	}
	return readOK(s.g, kind, func() (*pica.ComicsPage, error) { return s.c.Comics(c, t, a, k, h, o, n) })
}
func (s liveSource) ComicInfo(id string) (*pica.ComicInfo, error) {
	return readOK(s.g, "详情", func() (*pica.ComicInfo, error) { return s.c.ComicInfo(id) })
}
func (s liveSource) ComicCommentsPage(id string, n int) (*pica.CommentsPage, error) {
	return readOK(s.g, fmt.Sprintf("主评论第 %d 页", n), func() (*pica.CommentsPage, error) {
		p, err := s.c.ComicCommentsPage(id, n)
		top := s.g.top
		s.g.top = nil
		if err == nil && p != nil && p.Docs != nil && n == 1 {
			for _, m := range top {
				if validID.MatchString(m.Id) && !m.Hide && (m.Comic == "" || m.Comic == id) {
					p.Docs = append(p.Docs, m)
				}
			}
		}
		if err == nil && (p == nil || p.Docs == nil) {
			return nil, errors.New("没有评论数组")
		}
		return p, err
	})
}
func (s liveSource) CommentChildren(id string, n int) (*pica.CommentChildrenPage, error) {
	return readOK(s.g, fmt.Sprintf("回复第 %d 页", n), func() (*pica.CommentChildrenPage, error) {
		p, err := s.c.CommentChildren(id, n)
		if err == nil && (p == nil || p.Docs == nil) {
			return nil, errors.New("没有回复数组")
		}
		return p, err
	})
}
func (s liveSource) halted() error {
	if s.g.stop != nil {
		return s.g.stop
	}
	return s.g.root.Err()
}

// The SDK may include response text in an error. Only our own diagnostics
// pass through to output files.
func detailOf(err error) string {
	var v *readError
	if errors.As(err, &v) {
		return v.desc
	}
	return "本次读取未完成"
}
func stopped(s source) error {
	if c, ok := s.(interface{ halted() error }); ok {
		return c.halted()
	}
	return nil
}
