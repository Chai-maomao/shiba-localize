package main

import (
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode"

	pica "github.com/niuhuan/pica-go"
)

const pikaHot = 100
const ehHot = 50

type Work struct {
	Likes             int  `json:",omitempty"`
	Favorites         int  `json:",omitempty"`
	PopularityChecked bool `json:",omitempty"`

	ID, Title, Author, Format, Language string
	Pages                               int
}
type Entry struct {
	Imported bool
	Work
	Counts
	MainPages, AvailablePages, ReplyPages, ReplyThreads, ReplyThreadsRead int
	FinishedMain, FinishedReplies                                         bool
	CrossCheck, Note                                                      string
	SampledAt                                                             string `json:",omitempty"`
}

func (e Entry) PopularRaw() bool {
	if e.Language != "生肉标记" || e.Leads > 0 || e.Doing > 0 || e.Imported {
		return false
	}
	if e.Gallery() != "" {
		return e.Favorites >= ehHot && e.CrossCheck == "EH 中文标题未匹配"
	}
	return e.Likes >= pikaHot && e.CrossCheck == "同作者首页未匹配"
}

func (e Entry) Tier(minimum int) string {
	switch {
	case e.Leads > 0 || e.Doing > 0 || e.CrossCheck == "匹配到中文条目":
		return "先查版本"
	case e.Language != "生肉标记":
		return "语言待核"
	case e.Strong < minimum:
		return "继续观察"
	default:
		return "优先看"
	}
}
func (e Entry) Coverage() string {
	if e.Gallery() != "" {
		return "公开评论区"
	}
	if e.Imported {
		return "本地导入 · 覆盖率未知"
	}
	if e.MainPages == 0 {
		return "没有读到主评"
	}
	all := "?"
	if e.AvailablePages > 0 {
		all = itoa(e.AvailablePages)
	}
	more := ""
	if !e.FinishedMain || !e.FinishedReplies {
		more = " · 部分"
	}
	return itoa(e.MainPages) + "/" + all + " 页 · 回复 " + itoa(e.ReplyPages) + " 页" + more
}
func itoa(i int) string { return strconv.Itoa(i) }

var bracket = regexp.MustCompile("[\\[【（(〈《「〔]([^\\[\\]【】()（）〈〉《》「」〔〕]{1,55})[\\]】）)〉》」〕]")
var event = regexp.MustCompile("(^|[ (（\\[【])(c[0-9]{2,3}|comitia[0-9]+|コミティア[0-9]+|コミックマーケット[0-9]+)($|[ 〕】\\]）)])")

func isRaw(s string) bool {
	s = normalize(s)
	return anyPart(s, "生肉", "日文原版", "日语原版", "日本语版", "日文版", "日语版", "日文原档", "无汉化", "未汉化", "未翻译", "求汉化", "待汉化", "日文无修") ||
		s == "raw" || s == "raws" || s == "日语" || s == "日文" || s == "日" || s == "日本语" || s == "japanese" || s == "jp"
}
func translated(s string) bool {
	s = normalize(s)
	if isRaw(s) && !anyPart(s, "双语", "双版本", "熟肉", "中日对照", "汉化组", "中文版", "中文汉化", "附汉化", "含汉化") && (!strings.Contains(s, "汉化版") || anyPart(s, "无汉化版", "未汉化版", "求汉化版")) {
		return false
	}
	return anyPart(s, "汉化", "中国翻訳", "中国翻译", "中文", "中文版", "中译", "翻译组", "chinese", "translationteam", "汉译", "熟肉", "简中", "繁中", "简体", "繁体", "中字", "机翻", "汉翻", "汉字版", "中日对照", "个人翻译", "中日双语") || s == "cn" || s == "zh"
}
func teamKnown(s string) bool {
	s = normalize(s)
	return s != "" && s != "无" && s != "unknown" && s != "暂无" && s != "なし" && s != "未填" && s != "不详" && s != "原版" && s != "无名" && s != "none" && s != "null" && s != "未知" && !isRaw(s)
}
func flags(x pica.ComicSimple, tags []string, team string) (selected, raw, zh, doujin, foreign bool) {
	labels := append(append([]string{}, x.Categories...), tags...)
	for _, sub := range bracket.FindAllStringSubmatch(strings.ToLower(x.Title), -1) {
		labels = append(labels, sub[1])
	}
	for _, label := range labels {
		n := normalize(label)
		selected = selected || topicLabel(n)
		raw = raw || isRaw(n)
		zh = zh || translated(n)
		doujin = doujin || anyPart(n, "同人志", "同人本", "短篇同人", "doujin", "同人誌") || n == "同人" || n == "同人作品"
		foreign = foreign || anyPart(n, "韩文", "韩语", "英文版", "英语版", "english", "korean", "thai版", "韩漫", "无字版", "无对白", "无文字", "纯图", "文字なし") || n == "泰文" || n == "英文" || n == "英语"
	}
	zh = zh || teamKnown(team)
	name := normalize(x.Title)
	zh = zh || anyPart(name, "汉化组", "个人汉化", "中国翻訳", "中国翻译", "中文翻译", "中文版", "中字版", "熟肉版")
	if !zh {
		raw = raw || strings.HasSuffix(name, "生肉") || strings.HasPrefix(name, "生肉") || strings.HasSuffix(name, "日文版")
	}
	doujin = doujin || event.MatchString(strings.ToLower(x.Title))
	selected = selected || topic.ID == "all" || topic.ID == "fan" && doujin
	return
}
func hasKana(title string) bool {
	return strings.ContainsFunc(title, func(ch rune) bool { return unicode.Is(unicode.Hiragana, ch) || unicode.Is(unicode.Katakana, ch) })
}
func identify(info *pica.ComicInfo) (Work, string) {
	x := info.ComicSimple
	y, r, z, d, f := flags(x, info.Tags, info.ChineseTeam)
	if z {
		return Work{}, "中文标记"
	}
	if f {
		return Work{}, "其他语言或无字"
	}
	if !y {
		return Work{}, "缺少所选类型标签"
	}
	lang := "生肉标记"
	if !r {
		if !hasKana(x.Title) {
			return Work{}, "缺少日文依据"
		}
		lang = "标题有假名"
	}
	form := "类型待核"
	if d {
		form = "同人线索"
	}
	return Work{Likes: x.LikesCount, PopularityChecked: true, ID: x.Id, Title: x.Title, Author: x.Author, Pages: x.PagesCount, Format: form, Language: lang}, ""
}

// Only flag a possible other edition on a conservative match. Metadata alone
// cannot rule out a retitled translation. Preserve chapter and edition numbers.
func editionKey(x pica.ComicSimple) string {
	a := normalize(x.Author)
	if a == "" || a == "未知" || a == "佚名" || a == "unknown" || a == "不详" {
		return ""
	}
	s := bracket.ReplaceAllStringFunc(x.Title, func(piece string) string {
		n := normalize(piece)
		if isRaw(n) || translated(n) || n == "digital" || n == "dl版" || n == "デジタル" || n == "电子版" || n == "无修正" {
			return ""
		}
		return piece
	})
	n := normalize(s)
	if len([]rune(n)) < 4 {
		return ""
	}
	return a + "|" + n
}
func order(list []Entry, min int) {
	priorities := map[string]int{"优先看": 0, "先查版本": 1, "语言待核": 2, "继续观察": 3}
	sort.SliceStable(list, func(i, j int) bool {
		a, b := list[i], list[j]
		if x, y := priorities[a.Tier(min)], priorities[b.Tier(min)]; x != y {
			return x < y
		}
		if a.Strong != b.Strong {
			return a.Strong > b.Strong
		}
		if a.Recent != b.Recent {
			return a.Recent > b.Recent
		}
		if a.Agree != b.Agree {
			return a.Agree > b.Agree
		}
		if a.Last != b.Last {
			return a.Last > b.Last
		}
		return a.ID < b.ID
	})
}

// PendingWork has no implicit zero count. It is kept apart from ranked rows.
type PendingWork struct {
	Work
	SiteComments int
	Reason       string
	Partial      bool
}
type Results struct {
	EHentai                    bool `json:",omitempty"`
	Time                       time.Time
	Entries                    []Entry
	Checked, Details, Requests int
	Routes                     []string
	Skip                       map[string]int
	Stop                       string
	Demo                       bool
	Pending                    []PendingWork `json:",omitempty"`
	Warnings                   []string      `json:",omitempty"`
	Retries                    int           `json:",omitempty"`
	ResumeOf                   string        `json:",omitempty"`
	ExpandedFrom               string        `json:",omitempty"`
	Min                        int           `json:",omitempty"`
	excluded                   map[string]bool
}
