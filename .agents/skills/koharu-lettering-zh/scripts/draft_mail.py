"""生成本地代传草稿，不连接邮箱。"""
import argparse
from pathlib import Path
from zipfile import is_zipfile


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--title", required=True)
    parser.add_argument("--author")
    parser.add_argument("--category")
    parser.add_argument("--tags")
    parser.add_argument("--intro")
    parser.add_argument("--credit", default="柴猫猫个人汉化")
    parser.add_argument("--to", default="yingtingyishu@outlook.com")
    parser.add_argument("--greeting", default="受人尊敬的骑士")
    parser.add_argument("--zip", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reply", action="store_true")
    mode.add_argument("--message")
    parser.add_argument("--draft-dir", type=Path, help="本岗归档目录")
    args = parser.parse_args()
    if args.zip and (args.zip.suffix.lower() != ".zip" or not is_zipfile(args.zip)):
        parser.error("请指定已核验的阅读 ZIP")

    title = args.title.strip().removesuffix("[中国翻訳]").strip()
    if not title:
        parser.error("缺少作品原题")
    header = [f"收件人：{args.to}", "主题：漫画代传",
              f"附件：{args.zip.name if args.zip else '待添加阅读包'}"]
    appendix = ["附录：作品信息", f"标题：{title}[中国翻訳]"]
    for label, value in [("原作者", args.author), ("汉化", args.credit),
                         ("分类", args.category), ("建议tag", args.tags), ("简介", args.intro)]:
        if value and value.strip():
            appendix.append(f"{label}：{value.strip()}")
        elif label != "简介":
            header.append(f"待确认：{label}")

    opening = ("非常感谢您的回信，并请容许我对再次打扰表达歉意。"
               if args.reply else "再次打扰您了，非常抱歉。")
    message = args.message or f"{opening}\n\n新的汉化作品，请您过目。"
    draft = "\n\n".join(["\n".join(header), f"{args.greeting}，\n您好！", message,
                        "再次致以诚挚的感谢。", "您的，\n柴猫猫", "\n".join(appendix)]) + "\n"
    if args.zip:
        folder = args.draft_dir or Path(__file__).resolve().parents[4] / ".cast-jobs" / "邮件归档" / args.zip.stem
        folder.mkdir(parents=True, exist_ok=True)
        for index in range(1, 10000):
            suffix = "" if index == 1 else f" ({index})"
            path = folder / (f"{args.zip.stem} - 漫画代传草稿{suffix}.txt")
            try:
                with path.open("x", encoding="utf-8") as output:
                    output.write(draft)
                break
            except FileExistsError:
                continue
        else:
            parser.error("无法分配新的草稿文件名")
    print(draft, end="")


if __name__ == "__main__":
    main()
