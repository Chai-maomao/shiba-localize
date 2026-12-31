package main

import (
	"encoding/hex"
	"errors"
	"unicode/utf16"
	"unsafe"

	"golang.org/x/sys/windows"
	"golang.org/x/sys/windows/registry"
)

// Optional compatibility with the previous per-user configuration. No
// credentials are requested for the offline analyzer, tests or report generation.
func useAccount(login func(string, string) error) error {
	const problem = "没有可用的旧版哔咔配置，请直接填写账号和密码。"
	key, err := registry.OpenKey(registry.CURRENT_USER, "Environment", registry.QUERY_VALUE)
	if err != nil {
		return errors.New(problem)
	}
	defer key.Close()
	username, _, e1 := key.GetStringValue("PICA_USERNAME")
	encrypted, _, e2 := key.GetStringValue("PICA_PASSWORD_DPAPI")
	if e1 != nil || e2 != nil || username == "" || encrypted == "" {
		return errors.New(problem)
	}
	raw, err := hex.DecodeString(encrypted)
	if err != nil || len(raw) == 0 {
		return errors.New(problem)
	}
	src := windows.DataBlob{Size: uint32(len(raw)), Data: &raw[0]}
	var out windows.DataBlob
	if err = windows.CryptUnprotectData(&src, nil, nil, 0, nil, windows.CRYPTPROTECT_UI_FORBIDDEN, &out); err != nil {
		return errors.New(problem)
	}
	defer windows.LocalFree(windows.Handle(uintptr(unsafe.Pointer(out.Data))))
	if out.Size < 2 || out.Size%2 != 0 {
		return errors.New(problem)
	}
	units := unsafe.Slice((*uint16)(unsafe.Pointer(out.Data)), int(out.Size)/2)
	defer clear(units)
	runes := utf16.Decode(units)
	defer clear(runes)
	return login(username, string(runes))
}
