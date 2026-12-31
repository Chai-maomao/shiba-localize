package main

import (
	"regexp"
	"strings"
	"time"
	"unicode"
)

// Multiple spellings in the same comment or from the same author are not extra votes.
var fold = strings.NewReplacer(
	"韓", "韩", "驗", "验", "證", "证", "碼", "码", "賬", "账", "戀", "恋",
	"漢", "汉", "譯", "译", "體", "体", "簡", "简", "國", "国", "園", "园", "語", "语",
	"這", "这", "個", "个", "沒", "没", "麼", "么", "誰", "谁", "嗎", "吗", "來", "来",
	"謝", "谢", "幫", "帮", "過", "过", "還", "还", "點", "点", "組", "组", "種", "种",
	"歡", "欢", "機", "机", "經", "经", "無", "无", "時", "时", "會", "会", "開", "开",
	"書", "书", "閱", "阅", "發", "发", "終", "终", "圖", "图", "齊", "齐", "跡", "迹",
	"動", "动", "請", "请", "應", "应", "願", "愿", "給", "给", "後", "后", "馬", "马",
	"別", "别", "趕", "赶", "養", "养", "話", "话", "聲", "声", "頭", "头", "進", "进",
	"隻", "只", "讀", "读", "臺", "台", "買", "买", "裡", "里", "裏", "里", "樓", "楼",
	"轉", "转", "條", "条", "評", "评", "論", "论", "對", "对", "愛", "爱", "見", "见",
	"懸", "悬", "萬", "万", "費", "费", "錢", "钱", "網", "网", "傳", "传", "約", "约",
	"櫻", "樱", "與", "与", "·", " ", "﹖", "?", "✚", "+", "許", "许", "簽", "签",
	"長", "长", "將", "将", "類", "类", "號", "号", "潤", "润", "專", "专", "樣", "样",
	"連", "连", "載", "载", "區", "区", "煩", "烦", "異", "异", "續", "续", "聞", "闻",
	"實", "实", "歐", "欧", "單", "单", "購", "购", "張", "张", "捨", "舍", "於", "于",
	"順", "顺", "遲", "迟", "師", "师", "該", "该", "說", "说", "務", "务", "習", "习",
	"臉", "脸", "獵", "猎", "職", "职", "認", "认", "領", "领", "預", "预", "爲", "为",
	"為", "为", "達", "达", "隨", "随", "並", "并", "獻", "献", "貓", "猫", "難", "难",
	"邊", "边", "喚", "唤", "聯", "联", "彙", "汇", "牆", "墙", "臨", "临", "託", "托",
	"誘", "诱", "頁", "页", "輕", "轻", "講", "讲", "尋", "寻", "滿", "满", "畫", "画",
	"義", "义", "題", "题", "製", "制",
)

func normalize(s string) string {
	s = strings.Map(func(r rune) rune {
		if r >= 0xff01 && r <= 0xff5e {
			r -= 0xfee0
		}
		return unicode.ToLower(r)
	}, s)
	s = fold.Replace(s)
	return strings.Map(func(r rune) rune {
		if unicode.IsLetter(r) || unicode.IsDigit(r) || r == '?' || r == '+' {
			return r
		}
		return -1
	}, s)
}
func anyPart(s string, words ...string) bool {
	for _, w := range words {
		if strings.Contains(s, w) {
			return true
		}
	}
	return false
}

var sentence = regexp.MustCompile("[。！!；;\\n\\r]+")
var quote = regexp.MustCompile("(?m)^\\s*[>＞].*$")
var notThis = regexp.MustCompile("(求|想|等|有).{0,6}(翻译器|翻译软件|翻译工具|翻译插件|翻译app|名字|其他作品|下一话的|下一章的|另外一本|别的本|评论区|这条评论|这句话|封面文字|英文版|英译|韩译|日译|翻成英文)|翻译(一下)?(楼上|楼下|下一话|下一章|续集|续作|这段|这句|这个词|评论|成英语|成英文|软件|工具|插件|器|app|机)|汉化组(在吗|吗|呢|名字|名叫|叫什|地址|招人|收人|招聘|网址|链接|是谁|的群|的名字)|翻译得|翻译的[好真太]")
var ignore = regexp.MustCompile("(别|不要|不需要|不用|不必|无需|别再|别老|停止|没必要求|别一直|拒绝|不想|不打算|不再|没说要|不|别来)(再|一直|来|催|求|去|等|蹲|要|看|做|人|别|什么|给|搞|出){0,4}(汉化|翻译|中文|熟肉)|不用求了|谁在求|别催了|都在求|有人求|别刷|求你别|求别|求求别|别再问|不要再问|别再刷|不求人|不求了")
var target = regexp.MustCompile("汉化|翻译|熟肉|中文版?|中译|中字|汉译|中字版")
var ask = regexp.MustCompile("(有没(有)?|有没有人|有木有|有无|哪天|何时|啥时|什么时|几时|等了|等个|等一|蹲|跪求|求求|求|请问|何年|哪位|哪有|谁能|谁来|能不能|可以请|可不可以|希望|盼|想要|想看|想等|坐等|期待|需要|快来|请.{0,4}大佬|呼叫|召唤|许愿|能否|来个|来一个|来位|等|想问|想知道|什么时候).{0,13}(汉化|翻译|熟肉|中文版?|中译|中字|汉译)|(汉化|熟肉|中文版?|翻译|中译|汉译).{0,5}(在哪[里儿]?|哪里(有|看|找)|有没有|什么时候|何时|有[没木]有|有了[叫踢喊]|后[踢喊叫]|了[踢喊叫]|了记得[叫踢喊]|求踢|快来|呢\\??$|快出|出了[踢喊叫]|出来[踢喊叫])|(有|出|能|可以|能出|会|会有|能有|会出).{0,5}(汉化|熟肉|中文|翻译|中译).{0,5}(吗|么|嘛|没|了吗|没有|\\?)$|还没.{0,2}(汉化|熟肉|中文)|没人.{0,2}(汉化|翻译)|^(汉化|翻译|熟肉|中文)(呢|\\?+|pl[szz]+|please)$")
var available = regexp.MustCompile("(已(经)?有|早(就)?有|早就出|已经出|终于有|终于等到|找到|搜到|站内有|隔壁有|另有|本来就有|现在有|之前有|有了|有个|有)(了|过|个|的|这本|别的|完整|人|被|机翻|官方|个人|这本的){0,3}(汉化|翻译版|中文版|中文版本|熟肉|中译版|中文了)(了|在|版|[0-9]|自己|搜|去|链接|$)|已(经)?(被|完成|有人|有组|有人在|全文|全部|出|给)?(汉化|翻译)(了|完成|过|完|版|好|$)|(汉化|熟肉|中文版|中译版|机翻版)(版)?(已出|出来了|发布了|出了|有了|已发布|在[哪a-z0-9站]|链接|出完了|完成了|已经有了|好了|已完|来了|传了)|(感谢|多谢|谢谢|感恩|辛苦).{0,10}(汉化|翻译|嵌字)|^(有了|出了|汉化过了|翻过了)(呀|哦|啊|啦|吧|的)?$")
var conditional = regexp.MustCompile("([有出]了|[有出].*(版|化|肉|文|译)了?|汉化(了|好|后)|熟肉(了|好|后)).{0,6}([踢喊叫敲提醒]我|踢一下|记得[踢喊叫]|求踢|麻烦[踢喊叫])")
var question = regexp.MustCompile("吗|么$|嘛$|\\?|有没有|有木有|有无|有没有人|哪(里|儿|位)|何时|想问|请问|什么时候|有没")
var noVersion = regexp.MustCompile("(没|还没|木|还木|从没|并没|也没|都没|为何没|怎么没|咋没|仍没|还未|未|难道没|啥时候能|会|能|等|求|希望|要是|如果|等到|最好|想|盼|想要|想看|不知道|不知)有|没出|没汉化|无汉化|求个|是不是有|有没有|没找到|还没等到|就差|要有|愿意|没有人|没搜到")
var inProgress = regexp.MustCompile("(正在|在做|有人在|刚接|在搞|在弄|在翻|准备|打算|我来|我会|我想|我去|开始)(做|接|开|帮忙|给这本|动手|了|搞)?(汉化|翻译|嵌字)|已接坑|接坑了|接了这本|汉化中|在嵌字|在翻译中|有人接了")
var plus = regexp.MustCompile("^(同求|俺也一样|我也想要|我也是|我也要|俺也想|我也蹲|带我一个|带带我|蹲一个|蹲蹲|蹲|\\+1|加一|加1|求踢|同蹲|插眼|同等|俺也要|等我|踢我|俺也蹲|同上|我也|求同|同问|求)(呀|啊|哦|呢|了|我|一下|\\+1|1|蹲|\\?)*$")
var weak = regexp.MustCompile("啃不动(生肉)?|生肉.{0,4}(啃不动|看不懂|看不明白)|日(文|语).{0,3}(看不懂|不懂|苦手)|看不懂(日文|日语)|不懂日语|日语没学好")
var secondHalf = regexp.MustCompile("(汉化|翻译|熟肉|中文)(版)?(了|完|好|出来|完了)?(吗|么|了没|没|嘛|\\?)")
var workOther = regexp.MustCompile("(前作|上一本|上一篇|前篇|上篇|其他作品|别的作品|另一本|上集|上册|前几话|前几章|第一部|前两本|上一部|第二部|下一本|续集|下一部|下一话|下一章|英文版|韩文版).{0,6}(汉化|翻译|熟肉|中文)")

// Separate a request for this whole book from help decoding a line,
// discussion about a translating group, and readers quoting other users.
var fragment = regexp.MustCompile("(翻译|汉化|求|问).{0,7}(第[0-9零一二三四五六七八九十百两]+[页句行格]|这[页句段行]|这几个字|最后一句|这个词|其[他它]本子|软件|插件|配音|聊天记录)|(翻译|求|汉化)(一下|这本的|下)?标题|汉化组(名|的联系|还招|还收|怎么加)|中文配音|其他本子的汉化")
var reported = regexp.MustCompile("别来.{0,3}求|不需要.{0,3}(汉化|翻译)|希望没[有人]|有人(问|在问)|别刷屏")
var wish = regexp.MustCompile("有(人|个)?(汉化|翻译|熟肉|中文版?)(版)?就(更好|太好|好|可以)|^(翻译|汉化)(一下)?这本(吧|呀|好吗)|等.{0,4}(熟肉|汉化|中文|翻译).{0,6}(踢|提醒|喊|叫)我")
var existing = regexp.MustCompile("已经翻译(这本|好)了|汉化版在|这本(已经)?(汉化|翻译)过了|看过(这本的)?(汉化版|熟肉|中文版)|求(汉化版|熟肉|中文版)(的)?(链接|地址)|搜到(汉化版|中文名)")

type intent int

const (
	none intent = iota
	hint
	echo
	request
	lead
	underway
)

func classify(raw string, parentStrong bool) intent {
	raw = quote.ReplaceAllString(raw, "")
	result := none
	for _, phrase := range sentence.Split(raw, -1) {
		s := normalize(phrase)
		if s == "" {
			continue
		}
		if workOther.MatchString(s) || notThis.MatchString(s) || fragment.MatchString(s) || reported.MatchString(s) {
			continue
		}
		if target.MatchString(s) || parentStrong || anyPart(s, "接坑", "有了", "出了", "翻过", "机翻版", "嵌字", "有人接了") {
			if wish.MatchString(s) && !ignore.MatchString(s) {
				result = request
				continue
			}
			if !question.MatchString(s) && !conditional.MatchString(s) && !noVersion.MatchString(s) &&
				(target.MatchString(s) || parentStrong || strings.Contains(s, "机翻版")) && (available.MatchString(s) || existing.MatchString(s)) {
				return lead
			}
			if ignore.MatchString(s) {
				continue
			}
			if !question.MatchString(s) && !noVersion.MatchString(s) && inProgress.MatchString(s) {
				return underway
			}
			if anyPart(s, "求出处", "求作者", "不要再催", "别求", "同人汉化组招", "求原图", "谁说要", "求原版", "感谢", "谢谢", "辛苦了", "求生肉", "这翻译", "个人汉化作品") {
				continue
			}
			if target.MatchString(s) && (ask.MatchString(s) || conditional.MatchString(s) || secondHalf.MatchString(s)) {
				result = request
				continue
			}
		}
		if parentStrong && plus.MatchString(s) && result < echo {
			result = echo
		}
		if weak.MatchString(s) && result < hint {
			result = hint
		}
	}
	return result
}

type comment struct {
	ID, User, Text, Parent string
	Date                   time.Time
	Likes                  int
	Hidden                 bool
}
type Counts struct {
	Read, Strong, Recent, Agree, Weak, Unknown, Leads, Doing, Undated, RequestLikes int
	Last                                                                            string
}

func summarize(items []comment, now time.Time) Counts {
	var c Counts
	seen := map[string]bool{}
	parents := map[string]bool{}
	byPerson := map[string]intent{}
	recent := map[string]bool{}
	dated := map[string]bool{}
	var latest time.Time
	for _, m := range items {
		if !m.Hidden && m.Parent == "" && m.ID != "" && classify(m.Text, false) == request {
			parents[m.ID] = true
		}
	}
	for _, m := range items {
		if m.Hidden || strings.TrimSpace(m.Text) == "" || m.ID != "" && seen[m.ID] {
			continue
		}
		if m.ID != "" {
			seen[m.ID] = true
		}
		c.Read++
		typ := classify(m.Text, m.Parent != "" && parents[m.Parent])
		switch typ {
		case lead:
			c.Leads++
			continue
		case underway:
			c.Doing++
			continue
		case none:
			continue
		}
		key := strings.TrimSpace(m.User)
		if key == "" || key == "0" || key == "null" || key == "anonymous" || key == "deleted" || key == "undefined" {
			if typ == request {
				c.Unknown++
			}
			continue
		}
		if typ > byPerson[key] {
			byPerson[key] = typ
		}
		if typ == request {
			if m.Likes > 0 {
				c.RequestLikes += m.Likes
			}
			if !m.Date.IsZero() && !m.Date.After(now) {
				if latest.Before(m.Date) {
					latest = m.Date
				}
				dated[key] = true
				if !m.Date.Before(now.AddDate(0, 0, -90)) {
					recent[key] = true
				}
			}
		}
	}
	for key, k := range byPerson {
		switch k {
		case request:
			c.Strong++
			if !dated[key] {
				c.Undated++
			}
		case echo:
			c.Agree++
		case hint:
			c.Weak++
		}
	}
	if !latest.IsZero() {
		c.Last = latest.In(now.Location()).Format("2006-01-02")
	}
	c.Recent = len(recent)
	return c
}
