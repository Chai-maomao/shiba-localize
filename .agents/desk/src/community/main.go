package main

import (
	"bufio"
	"context"
	"flag"
	"fmt"
	"net/http"
	"os"
	"os/signal"
	"path/filepath"
	"strings"
	"time"
)

func jobContext() (context.Context, context.CancelFunc) {
	ctx, cancel := signal.NotifyContext(context.Background(), os.Interrupt)
	if os.Getenv("SHIBA_BOARD_DESKTOP") == "1" {
		go func() { bufio.NewReader(os.Stdin).ReadString('\n'); cancel() }()
	}
	return ctx, cancel
}

func logLine(s string) { fmt.Println(s) }
func keepMinimum(v *Results, cfg *options) {
	explicitMin := false
	flag.Visit(func(f *flag.Flag) {
		if f.Name == "min" {
			explicitMin = true
		}
	})
	if !explicitMin && v.Min > 0 {
		cfg.Min = v.Min
	}
}
func run() int {
	cfg := defaultOptions()
	preview := flag.String("preview", "", "离线预览")
	library := flag.String("library", "", "更新统一榜单 eh、pika、both 或 view")
	var eh bool
	var base string
	flag.BoolVar(&eh, "ehentai", false, "搜索 E-Hentai 公开日文漫画与同人志")
	flag.StringVar(&base, "base", "", "向已有在线汇总追加 E-Hentai 作品")
	var online, config, demo bool
	var destination, input, ids, offline, resume, expand string
	flag.StringVar(&expand, "expand", "", "沿用历史汇总，补读未读页并扩大作品范围")
	flag.StringVar(&resume, "resume", "", "从在线汇总 JSON 中补采失败作品，保留已完成作品")
	flag.BoolVar(&online, "online", false, "只读抽样哔咔，用本机当前用户的设置登录一次")
	flag.BoolVar(&config, "check", false, "本机检查配置，不联网，不显示账号内容")
	flag.BoolVar(&demo, "demo", false, "生成离线模拟样例")
	flag.StringVar(&offline, "import", "", "从客户端导出的作品和评论 JSON 或 CSV 统计，不联网")
	flag.StringVar(&input, "input", "", "用本地汇总 JSON 重新生成报表，不联网")
	flag.StringVar(&destination, "out", "", "新建的输出目录，默认在当前目录按时间命名")
	flag.StringVar(&ids, "ids", "", "优先指定作品 ID，逗号分隔。仍核对标签")
	flag.IntVar(&cfg.Books, "books", cfg.Books, "最多查看评论区的作品数，1 至 50")
	flag.IntVar(&cfg.Listing, "listing", cfg.Listing, "每个候选来源最多列表页，1 至 6。扩样时可设为 0，只补读旧榜")
	flag.IntVar(&cfg.Comments, "pages", cfg.Comments, "每本最多主评论页，1 至 10")
	flag.IntVar(&cfg.Children, "replies", cfg.Children, "每本最多楼中楼页，0 至 30")
	flag.IntVar(&cfg.MaxRequests, "budget", cfg.MaxRequests, "含登录的请求上限，5 至 300")
	flag.IntVar(&cfg.Min, "min", cfg.Min, "进入优先区的最少独立求译人数")
	flag.IntVar(&cfg.CheckTranslations, "check-authors", cfg.CheckTranslations, "额外查前几位作者的最新一页，0 至 20")
	flag.DurationVar(&cfg.Gap, "gap", cfg.Gap, "每次请求完成后休息多久，至少 1.2s")
	flag.StringVar(&cfg.RawCategory, "raw-category", "", "可选，使用该原文类别全称")
	flag.StringVar(&cfg.TopicCategory, "topic-category", "", "可选，使用该作品类别全称")
	which := flag.String("topic", "all", "作品类型")
	account := flag.String("account", "", "工作台哔咔登录或退出")
	flag.Parse()
	if *account != "" {
		code, message := accountAction(*account, os.Stdin, nil)
		fmt.Println(message)
		return code
	}
	if !chooseTopic(*which) {
		fmt.Println("请选择有效类型")
		return 2
	}
	modes := 0
	for _, x := range []bool{*preview != "", *library != "", eh, online, config, demo, input != "", offline != "", resume != "", expand != ""} {
		if x {
			modes++
		}
	}
	if modes != 1 || flag.NArg() != 0 {
		fmt.Println("请选择一种模式，例如 CommunityBoard.exe -demo 或 CommunityBoard.exe -online")
		return 2
	}
	if base != "" && !eh || eh && ids != "" {
		fmt.Println("-base 仅用于 -ehentai，E-Hentai 不支持 -ids")
		return 2
	}
	if config {
		err := useAccount(func(user, password string) error { return nil })
		if err != nil {
			fmt.Println(err)
			return 2
		}
		fmt.Println("当前 Windows 用户的账号和加密配置可读，未连接网络。")
		return 0
	}
	if cfg.Books < 1 || cfg.Books > 50 || cfg.Listing < 0 || (cfg.Listing == 0 && expand == "") || cfg.Listing > 6 || cfg.Comments < 1 || cfg.Comments > 10 || cfg.Children < 0 || cfg.Children > 30 || cfg.CheckTranslations < 0 || cfg.CheckTranslations > 20 ||
		cfg.MaxRequests < 5 || cfg.MaxRequests > 300 || cfg.Gap < 1200*time.Millisecond || cfg.Gap > time.Minute || cfg.Min < 1 {
		fmt.Println("请用 -h 查看各参数范围")
		return 2
	}
	if *preview != "" {
		if err := previewFile(*preview, destination); err != nil {
			fmt.Println(err)
			return 1
		}
		fmt.Println("已打开离线预览，在线榜单未修改。")
		return 0
	}
	if *library != "" {
		if destination == "" {
			destination = "结果"
		}
		ctx, cancel := jobContext()
		defer cancel()
		if err := runLibrary(ctx, destination, *library, cfg); err != nil {
			fmt.Println(err)
			return 1
		}
		return 0
	}
	if expand != "" {
		if ids != "" {
			fmt.Println("扩样请勿同时使用 -ids")
			return 2
		}
		v, e := readReport(expand)
		if e != nil {
			fmt.Println(e)
			return 2
		}
		if err := checkExpansion(v); err != nil {
			fmt.Println(err)
			return 2
		}
		keepMinimum(v, &cfg)
		cfg.Expand = v
		online = true
		if cfg.Listing == 0 {
			fmt.Printf("只补读原有 %d 部中的未读页和未查作者，最多 %d 次请求。\n", len(v.Entries), cfg.MaxRequests)
		} else {
			fmt.Printf("原有 %d 部，优先补读未完成的页，再查新作品。本轮最多读 %d 部，%d 次请求。\n", len(v.Entries), cfg.Books, cfg.MaxRequests)
		}
	}
	var previous *Results
	if resume != "" {
		if ids != "" {
			fmt.Println("补采请勿同时使用 -ids")
			return 2
		}
		var err error
		previous, err = readReport(resume)
		if err != nil {
			fmt.Println(err)
			return 2
		}
		cfg.Explicit, err = pendingIDs(previous)
		if err != nil {
			fmt.Println(err)
			return 2
		}
		cfg.Books = len(cfg.Explicit)
		cfg.Resuming = true
		keepMinimum(previous, &cfg)
		online = true
		fmt.Printf("仅补读 %d 部待采作品，已读作品保留，结果另存。\n", len(cfg.Explicit))
	}
	if ids != "" {
		for _, id := range strings.Split(ids, ",") {
			id = strings.TrimSpace(id)
			if !validID.MatchString(id) {
				fmt.Println("作品 ID 不合格式。请只填 ID，不含网址")
				return 2
			}
			cfg.Explicit = append(cfg.Explicit, id)
		}
	}
	now := time.Now()
	if destination == "" {
		destination = filepath.Join("结果", now.Format("20060102-150405.000"))
	}
	if _, err := os.Lstat(destination); !os.IsNotExist(err) {
		fmt.Println("请选择此前没有的输出目录，以免覆盖旧结果")
		return 2
	}
	var res *Results
	switch {
	case offline != "":
		var err error
		res, err = importFile(offline, now)
		if err != nil {
			fmt.Println(err)
			return 2
		}
	case input != "":
		var err error
		res, err = readReport(input)
		if err != nil {
			fmt.Println(err)
			return 2
		}
		if os.Getenv("SHIBA_BOARD_DESKTOP") == "1" && len(res.Entries) == 0 && len(res.Pending) == 0 {
			fmt.Printf("%s 的汇总没有作品。请换一份汇总，或选择“搜索新作品”。\n", res.Time.Format("01月02日 15:04"))
			return 2
		}
	case demo:
		res = example(now)
	case eh:
		var old *Results
		if base != "" {
			var err error
			old, err = readReport(base)
			if err != nil {
				fmt.Println(err)
				return 2
			}
			if old.Demo || old.Requests == 0 || len(old.Pending) > 0 || (!old.EHentai && (old.Stop != "" || len(old.Warnings) > 0)) {
				fmt.Println("请使用已完成的在线汇总，或单独选 8")
				return 2
			}
			keepMinimum(old, &cfg)
		}
		ctx, cancel := jobContext()
		defer cancel()
		fmt.Println("读取 E-Hentai 公开目录与文字评论，按 Ctrl+C 停止。")
		client := &http.Client{Timeout: 25 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
		res = collectEH(ctx, client, cfg, now, old)
	case online:
		ctx, cancel := jobContext()
		defer cancel()
		var err error
		res, err = fetchPika(ctx, cfg, now, previous)
		if err != nil {
			fmt.Println(err)
			return 1
		}
	}
	if input != "" {
		keepMinimum(res, &cfg)
	}
	res.Min = cfg.Min
	order(res.Entries, cfg.Min)
	if e := writeResults(res, cfg.Min, destination); e != nil {
		fmt.Println("新建或写入结果失败，请核对输出目录", e)
		return 1
	}
	total, strong, preferred := 0, 0, 0
	for _, v := range res.Entries {
		total += v.Read
		strong += v.Strong
		if v.Tier(cfg.Min) == "优先看" {
			preferred++
		}
	}
	if len(res.Pending) > 0 {
		fmt.Printf("待补采 %d 部。详情中的评论总数不计作求译人数。恢复后选 6 补读。\n", len(res.Pending))
	}
	if len(res.Entries) == 0 && (len(res.Pending) > 0 || res.Stop != "") {
		fmt.Println("本轮无法得出求译人数。", res.Stop)
		fmt.Println("请打开", filepath.Join(destination, reportHTMLName(res)))
		return 3
	}
	fmt.Printf("汇总 %d 部，已读 %d 条评论及回复，按作品去重共 %d 人次，优先看 %d 部。\n", len(res.Entries), total, strong, preferred)
	fmt.Println("请打开", filepath.Join(destination, reportHTMLName(res)))
	if res.Stop != "" {
		fmt.Println("本次样本未完整采集", res.Stop)
		return 3
	}
	if len(res.Pending) > 0 || len(res.Warnings) > 0 {
		fmt.Println("本轮存在未完成的读取，详情见采样记录。")
		return 3
	}
	return 0
}
func main() {
	// Double click for a local menu. Opening the program never starts a login.
	in := bufio.NewReader(os.Stdin)
	if len(os.Args) > 1 {
		if len(os.Args) == 2 && !strings.HasPrefix(os.Args[1], "-") {
			file := os.Args[1]
			ext := strings.ToLower(filepath.Ext(file))
			if ext == ".json" || ext == ".csv" {
				kind := "-import"
				if filepath.Base(file) == "汇总.json" {
					kind = "-input"
				}
				dir := filepath.Join(filepath.Dir(file), "结果", time.Now().Format("20060102-150405.000"))
				os.Args = []string{os.Args[0], kind, file, "-out", dir}
				code := run()
				fmt.Println("按回车退出。")
				in.ReadString('\n')
				os.Exit(code)
			}
		}
		os.Exit(run())
	}
	read := func() string { line, _ := in.ReadString('\n'); return strings.Trim(strings.TrimSpace(line), "\"") }
	fmt.Println("社区求汉化榜")
	fmt.Println("  1   生成离线演示榜")
	fmt.Println("  2   导入评论 JSON 或 CSV")
	fmt.Println("  3   从上次的汇总 JSON 重新出榜")
	fmt.Println("  4   检查当前用户的账号设置（不联网）")
	fmt.Println("  5   登录哔咔，抽样读取作品与评论")
	fmt.Println("  6   补采未读到的评论，保留已完成的作品")
	fmt.Println("  7   扩大样本，优先补读未读页，再找新作品（最多 220 次请求）")
	fmt.Println("  8   搜索 E-Hentai 公开画廊和评论（无需账号）")
	fmt.Println("  9   向已有在线榜单追加 E-Hentai 作品")
	fmt.Print("选择编号，直接回车退出 > ")
	choice := read()
	switch choice {
	case "1":
		os.Args = append(os.Args, "-demo")
	case "2", "3":
		fmt.Print("拖入文件再按回车 > ")
		file := read()
		if file == "" {
			return
		}
		mode := "-import"
		if choice == "3" {
			mode = "-input"
		}
		os.Args = append(os.Args, mode, file)
	case "4":
		os.Args = append(os.Args, "-check")
	case "6", "7":
		fmt.Print("拖入汇总.json，直接回车选择最近一次哔咔结果 > ")
		file := read()
		if file == "" {
			bin, _ := os.Executable()
			var err error
			file, err = latestForUse(filepath.Join(filepath.Dir(bin), "结果"), choice == "7")
			if err != nil {
				fmt.Println(err)
				fmt.Println("按回车退出。")
				read()
				os.Exit(2)
			}
		}
		if choice == "7" {
			os.Args = append(os.Args, "-expand", file, "-listing", "4", "-books", "34", "-pages", "10", "-replies", "30", "-budget", "220", "-check-authors", "12")
		} else {
			os.Args = append(os.Args, "-resume", file)
		}
	case "8", "9":
		os.Args = append(os.Args, "-ehentai")
		if choice == "9" {
			fmt.Print("拖入已完成的在线汇总.json > ")
			file := read()
			if file == "" {
				return
			}
			os.Args = append(os.Args, "-base", file)
		}
	case "5":
		os.Args = append(os.Args, "-online")
	default:
		return
	}
	if choice != "4" {
		start, _ := os.Executable()
		if start != "" {
			os.Args = append(os.Args, "-out", filepath.Join(filepath.Dir(start), "结果", time.Now().Format("20060102-150405.000")))
		}
	}
	code := run()
	fmt.Println("按回车退出。")
	read()
	os.Exit(code)
}

func fetchPika(ctx context.Context, cfg options, now time.Time, previous *Results) (*Results, error) {
	fmt.Println("正在连接哔咔。只读作品目录、详情、评论与回复。")
	client, g, err := connect(ctx, cfg.MaxRequests, cfg.Gap)
	if err != nil {
		return nil, err
	}
	var cats []string
	if len(cfg.Explicit) == 0 && cfg.Listing > 0 {
		cats, err = categories(client, g)
		if err != nil {
			return nil, err
		}
		var matched []string
		for _, s := range cats {
			if topicLabel(s) || isRaw(s) {
				matched = append(matched, s)
			}
		}
		fmt.Printf("登录成功。找到 %d 个分类，匹配 %s\n", len(cats), strings.Join(matched, "、"))
	} else {
		fmt.Println("按作品 ID 读取。")
	}
	res := collect(liveSource{client, g}, cats, cfg, now, logLine)
	if previous != nil {
		combine(previous, res, cfg.Min)
	}
	res.Retries = g.retries
	res.Requests = g.calls
	if g.stop != nil {
		res.Stop = g.stop.Error()
	}
	if ctx.Err() != nil {
		res.Stop = "按用户要求停止"
	}
	return res, nil
}
