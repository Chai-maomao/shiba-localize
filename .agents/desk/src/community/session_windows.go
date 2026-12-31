package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
	"unsafe"

	"golang.org/x/sys/windows"
)

const authNeeded = "SHIBA_PICA_AUTH_REQUIRED"

var noSession = errors.New("哔咔登录不可用，请重新登录。")

func sessionPath() string {
	dir := os.Getenv("SHIBA_BOARD_PROFILE")
	if os.Getenv("SHIBA_BOARD_DESKTOP") != "1" || !filepath.IsAbs(dir) {
		return ""
	}
	return filepath.Join(dir, "pica-session.bin")
}

// Windows user protection. Only the session token is persisted.
func protectSession(data []byte, seal bool) ([]byte, error) {
	if len(data) == 0 || len(data) > 65536 {
		return nil, noSession
	}
	src := windows.DataBlob{Size: uint32(len(data)), Data: &data[0]}
	var out windows.DataBlob
	var err error
	if seal {
		err = windows.CryptProtectData(&src, nil, nil, 0, nil, windows.CRYPTPROTECT_UI_FORBIDDEN, &out)
	} else {
		err = windows.CryptUnprotectData(&src, nil, nil, 0, nil, windows.CRYPTPROTECT_UI_FORBIDDEN, &out)
	}
	if err != nil {
		return nil, noSession
	}
	defer windows.LocalFree(windows.Handle(uintptr(unsafe.Pointer(out.Data))))
	b := unsafe.Slice(out.Data, int(out.Size))
	defer clear(b)
	return append([]byte(nil), b...), nil
}
func validSession(token string) bool {
	if len(token) == 0 || len(token) > 32768 {
		return false
	}
	for _, ch := range token {
		if ch <= 32 || ch > 126 {
			return false
		}
	}
	return true
}
func saveSession(path, token string) error {
	if path == "" || !validSession(token) {
		return noSession
	}
	data := []byte(token)
	defer clear(data)
	blob, err := protectSession(data, true)
	if err != nil {
		return err
	}
	dir := filepath.Dir(path)
	if err = os.MkdirAll(dir, 0700); err != nil {
		return err
	}
	f, err := os.CreateTemp(dir, ".sign-in-*")
	if err != nil {
		return err
	}
	defer os.Remove(f.Name())
	_, err = f.Write(blob)
	done := f.Close()
	if err != nil {
		return err
	}
	if done != nil {
		return done
	}
	return os.Rename(f.Name(), path)
}
func loadSession(path string) (string, error) {
	f, err := os.Open(path)
	if err != nil {
		return "", noSession
	}
	defer f.Close()
	blob, err := io.ReadAll(io.LimitReader(f, 65537))
	if err != nil {
		return "", noSession
	}
	data, err := protectSession(blob, false)
	if err != nil {
		return "", noSession
	}
	defer clear(data)
	token := string(data)
	if !validSession(token) {
		return "", noSession
	}
	return token, nil
}

func accountAction(action string, input io.Reader, network http.RoundTripper) (int, string) {
	path := sessionPath()
	if path == "" {
		return 2, "未找到工作台的登录目录。"
	}
	if action == "logout" {
		if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
			return 2, "未能移除本机登录信息，请检查目录权限。"
		}
		return 0, "已退出本工作台的哔咔账号。"
	}
	if action != "login" && action != "legacy" {
		return 2, "未知操作。"
	}
	ctx, cancel := context.WithTimeout(context.Background(), 25*time.Second)
	defer cancel()
	c, g := pikaClient(ctx, 1, 0, network)
	login := func(user, pass string) error {
		if strings.TrimSpace(user) == "" || pass == "" {
			return errors.New("请输入哔咔账号和密码。")
		}
		err := c.Login(strings.TrimSpace(user), pass)
		if g.stop != nil {
			return g.stop
		}
		if err != nil || !g.signed || g.lastStatus != 200 || !validSession(c.Token) {
			return errors.New("哔咔没有返回有效登录信息，请核对账号或在客户端完成验证。")
		}
		return nil
	}
	var err error
	if action == "legacy" {
		err = useAccount(login)
	} else {
		var form struct{ User, Password string }
		if json.NewDecoder(io.LimitReader(input, 16384)).Decode(&form) != nil {
			return 2, "请重新填写账号和密码。"
		}
		err = login(form.User, form.Password)
		form.Password = ""
	}
	if err != nil {
		return 1, err.Error()
	}
	if saveSession(path, c.Token) != nil {
		return 2, "哔咔验证通过，但未能保存本机登录信息。请检查目录权限。"
	}
	return 0, "已登录哔咔。"
}
func desktopAuthError() {
	if sessionPath() != "" {
		fmt.Println(authNeeded)
	}
}
