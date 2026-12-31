package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	pica "github.com/niuhuan/pica-go"
)

const serviceHost = "picaapi.picacomic.com"

var readPath = regexp.MustCompile("^/(categories|comics|comics/[a-zA-Z0-9_-]+(/comments)?|comments/[a-zA-Z0-9_-]+/childrens)$")
var validID = regexp.MustCompile("^[a-zA-Z0-9_-]{1,100}$")
var errBudget = errors.New("达到本次请求上限")
var errBlocked = errors.New("请求超出本工具的只读范围")
var errDenied = errors.New("哔咔请求未成功，已停止")

type guard struct {
	root                     context.Context
	network                  http.RoundTripper
	gap                      time.Duration
	limit, calls, lastStatus int
	signed                   bool
	next                     time.Time
	stop                     error
	lastRead                 *readError
	retries                  int
	notify                   func(string)
	wait                     func(context.Context, time.Duration) error
	notBefore                time.Time
	top                      []pica.Comment
}

// Only emit an allowlisted diagnosis. Do not print arbitrary response bodies.
func httpDiagnosis(code int, body io.Reader, login bool) string {
	switch code {
	case 401, 403:
		return "请在正常客户端确认登录和访问权限"
	case 429:
		return "出现访问频率限制，不会自动重试"
	case 301, 302, 303, 307, 308:
		return "为避免把登录或请求信息转发给别处，程序不会跟随重定向"
	}
	if code >= 500 {
		return "站点服务暂不可用"
	}
	if code != 400 || !login {
		return "本次未重试"
	}
	var meta struct {
		Message string
		Error   string
	}
	if body != nil && json.NewDecoder(io.LimitReader(body, 8192)).Decode(&meta) == nil {
		m := normalize(meta.Message + " " + meta.Error)
		switch {
		case anyPart(m, "captcha", "challenge", "verify", "verification", "验证", "驗證"):
			return "需要人工验证，请使用正常客户端"
		case anyPart(m, "invalidemailorpassword", "invalidcredentials", "incorrectpassword", "wrongpassword", "帐号或密码不正确", "密码错误", "invalidusernameorpassword"):
			return "账号或密码未被接受，请在正常客户端核实"
		case anyPart(m, "unsupportedversion", "outdatedversion", "clientversion", "versionnotsupported", "版本过低"):
			return "服务提示客户端版本不受支持"
		case anyPart(m, "ratelimit", "toomanyrequests"):
			return "访问频率受限"
		}
	}
	return "无法从状态码确定原因，请先在常用客户端核实登录"
}

type readError struct {
	desc      string
	temporary bool
}

func (e *readError) Error() string { return e.desc }

func retryTime(now time.Time, hint string) time.Time {
	if hint == "" {
		return time.Time{}
	}
	if i, err := strconv.ParseUint(strings.TrimSpace(hint), 10, 64); err == nil {
		if i > 60*60*24 {
			return now.Add(24 * time.Hour)
		}
		return now.Add(time.Duration(i) * time.Second)
	}
	when, _ := http.ParseTime(hint)
	return when
}
func waitFor(ctx context.Context, d time.Duration) error {
	if d <= 0 {
		return ctx.Err()
	}
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-timer.C:
		return ctx.Err()
	case <-ctx.Done():
		return ctx.Err()
	}
}
func (g *guard) pause(d time.Duration) error {
	if d <= 0 {
		return g.root.Err()
	}
	if g.wait != nil {
		return g.wait(g.root, d)
	}
	return waitFor(g.root, d)
}
func (g *guard) RoundTrip(req *http.Request) (*http.Response, error) {
	g.lastRead = nil
	g.top = nil
	if g.stop != nil {
		return nil, g.stop
	}
	if g.calls >= g.limit {
		g.stop = errBudget
		return nil, g.stop
	}
	u := req.URL
	login := req.Method == http.MethodPost && u.Path == "/auth/sign-in" && u.RawQuery == "" && !g.signed
	if u.User != nil || u.Host != serviceHost || (req.Host != "" && req.Host != serviceHost) ||
		u.Scheme != "https" || u.RawPath != "" || u.Opaque != "" ||
		!(login || (req.Method == "GET" && readPath.MatchString(u.Path))) {
		g.stop = errBlocked
		return nil, g.stop
	}
	if login {
		g.signed = true
	}
	if err := g.pause(time.Until(g.next)); err != nil {
		g.stop = err
		return nil, err
	}
	if g.root.Err() != nil {
		g.stop = g.root.Err()
		return nil, g.stop
	}
	g.calls++
	g.lastStatus = 0
	ctx, cancel := context.WithCancel(req.Context())
	stop := context.AfterFunc(g.root, cancel)
	resp, err := g.network.RoundTrip(req.Clone(ctx))
	g.next = time.Now().Add(g.gap)
	if err != nil {
		stop()
		cancel()
		var ne net.Error
		if !login && g.root.Err() == nil && (errors.Is(err, context.DeadlineExceeded) || errors.As(err, &ne) && ne.Timeout()) {
			g.lastRead = &readError{"请求超时", true}
			return nil, g.lastRead
		}
		g.stop = errors.New("未能与哔咔建立可信 HTTPS 连接，未重试")
		return nil, g.stop
	}
	resp.Body = &closeRead{resp.Body, func() { stop(); cancel() }}
	g.lastStatus = resp.StatusCode
	code := resp.StatusCode
	if code == http.StatusOK && !login && (strings.HasSuffix(u.Path, "/comments") || strings.HasSuffix(u.Path, "/childrens")) {
		// The SDK returns only the ordinary docs. Read the public comment
		// envelope to keep separately pinned posts and catch API-level failures.
		const capBytes = 8 << 20
		var env struct {
			Code json.Number
			Data struct {
				TopComments []pica.Comment `json:"topComments"`
			}
		}
		b, e := io.ReadAll(io.LimitReader(resp.Body, capBytes+1))
		resp.Body.Close()
		if e != nil || len(b) > capBytes || json.Unmarshal(b, &env) != nil {
			g.lastRead = &readError{"没有取得完整的评论响应", false}
			return nil, g.lastRead
		}
		if n, e := env.Code.Int64(); e == nil && n >= 300 && n < 600 {
			code = int(n)
		}
		if code == http.StatusOK && u.Query().Get("page") == "1" && strings.HasSuffix(u.Path, "/comments") {
			g.top = env.Data.TopComments
		}
		resp.Body = io.NopCloser(bytes.NewReader(b))
	}
	if code < 200 || code >= 300 {
		if !login && (code == 401 || code == 403) {
			desktopAuthError()
		}
		if !login && (code == 502 || code == 503 || code == 504 || code == 404 || code == 410) {
			defer resp.Body.Close()
			msg := fmt.Sprintf("HTTP %d", code)
			data, _ := io.ReadAll(io.LimitReader(resp.Body, 8192))
			low := strings.ToLower(string(data))
			if anyPart(low, "captcha", "too many requests", "rate limit", "ratelimit", "challenge", "verify you are", "access denied", "forbidden", "限制访问", "人机验证", "人機驗證", "請求過於頻繁", "请求过于频繁") {
				g.stop = fmt.Errorf("%s，服务要求验证或限制访问，本轮已停止", msg)
				return nil, g.stop
			}
			var meta struct {
				Error   string
				Message string
			}
			if json.Unmarshal(data, &meta) == nil && meta.Error == "4444" && strings.EqualFold(meta.Message, "server error") {
				msg += "，站点错误码 4444"
			}
			g.notBefore = retryTime(time.Now(), resp.Header.Get("Retry-After"))
			if time.Until(g.notBefore) > time.Minute {
				g.stop = fmt.Errorf("%s，服务要求稍后再试，本轮停止", msg)
				return nil, g.stop
			}
			if g.notBefore.After(g.next) {
				g.next = g.notBefore
			}
			g.lastRead = &readError{msg, code >= 500}
			return nil, g.lastRead
		}
		detail := httpDiagnosis(code, resp.Body, login)
		resp.Body.Close()
		stage := "读取"
		if login {
			stage = "登录"
		}
		g.stop = fmt.Errorf("%s阶段，%w（HTTP %d）。%s", stage, errDenied, code, detail)
		return nil, g.stop
	}
	return resp, nil
}

type closeRead struct {
	io.ReadCloser
	cleanup func()
}

func (c *closeRead) Close() error { defer c.cleanup(); return c.ReadCloser.Close() }

func pikaClient(ctx context.Context, limit int, gap time.Duration, network http.RoundTripper) (*pica.Client, *guard) {
	if network == nil {
		tr := http.DefaultTransport.(*http.Transport).Clone()
		tr.TLSClientConfig = nil
		tr.MaxConnsPerHost = 1
		network = tr
	}
	g := &guard{root: ctx, network: network, gap: gap, limit: limit, notify: logLine}
	c := &pica.Client{Client: http.Client{Transport: g, Timeout: time.Second*25 + gap,
		CheckRedirect: func(*http.Request, []*http.Request) error { return errBlocked }}}
	return c, g
}

func connect(ctx context.Context, limit int, gap time.Duration) (*pica.Client, *guard, error) {
	c, g := pikaClient(ctx, limit, gap, nil)
	if path := sessionPath(); path != "" {
		token, err := loadSession(path)
		if err != nil {
			desktopAuthError()
			return c, g, noSession
		}
		c.Token = token
		g.signed = true
		return c, g, nil
	}
	err := useAccount(func(name, pwd string) error {
		e := c.Login(name, pwd)
		if g.stop != nil {
			return g.stop
		}
		if e != nil || !g.signed || g.lastStatus != 200 {
			return errors.New("登录没有成功。请在官方客户端核实账号或验证要求。本轮不重试")
		}
		return nil
	})
	return c, g, err
}
func categories(c *pica.Client, g *guard) ([]string, error) {
	cats, e := readOK(g, "分类", c.Categories)
	if g.stop != nil {
		return nil, g.stop
	}
	if e != nil || len(cats) == 0 {
		return nil, errors.New("没有读到分类列表，请核实客户端接口版本")
	}
	var titles []string
	for _, item := range cats {
		if strings.TrimSpace(item.Title) != "" && !item.IsWeb {
			titles = append(titles, strings.TrimSpace(item.Title))
		}
	}
	return titles, nil
}
