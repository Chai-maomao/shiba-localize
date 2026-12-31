package main

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"strings"
)

//go:embed topics.json
var topicJSON []byte

type topicDef struct {
	ID, Name, Tag, EH string
	Aliases           []string
}

var topic topicDef
var ehSearch string

func init() { chooseTopic("all") }
func chooseTopic(id string) bool {
	var entries []topicDef
	if err := json.Unmarshal([]byte(strings.TrimPrefix(string(topicJSON), "\ufeff")), &entries); err != nil {
		panic(err)
	}
	for _, t := range entries {
		if t.ID != id {
			continue
		}
		topic = t
		ehSearch = "language:japanese$ -language:translated$"
		if t.EH != "" && t.ID != "fan" {
			filter := t.EH + "$"
			if strings.Contains(t.EH, " ") {
				filter = fmt.Sprintf("\"%s$\"", t.EH)
			}
			ehSearch = filter + " " + ehSearch
		}
		return true
	}
	return false
}
func topicLabel(s string) bool {
	n := normalize(s)
	if n == "" || topic.ID == "all" {
		return false
	}
	if n == normalize(topic.Tag) {
		return true
	}
	for _, v := range topic.Aliases {
		if n == normalize(v) {
			return true
		}
	}
	return false
}
func ehMatch(raw string) bool {
	if !strings.HasPrefix(raw, "ta_") {
		return false
	}
	tag := strings.TrimPrefix(raw, "ta_")
	if tag == topic.EH {
		return true
	}
	ns, value, ok := strings.Cut(tag, ":")
	if !ok || ns == "artist" || ns == "group" || ns == "language" || ns == "character" || ns == "parody" {
		return false
	}
	return topicLabel(value)
}
