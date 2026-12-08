"""Message language: Japanese when the system language is Japanese (LANG=ja_JP...), otherwise English.
メッセージの言語: システムの言語が日本語（LANG=ja_JP…）なら日本語、それ以外は英語。"""
import os

JA = (os.environ.get("LC_ALL") or os.environ.get("LC_MESSAGES") or os.environ.get("LANG") or "").startswith("ja")


def M(en, ja):
    return ja if JA else en
