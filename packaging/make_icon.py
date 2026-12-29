"""앱 아이콘 만들기 (개발용 — Pillow 필요). 결과물은 저장소에 함께 올린다.
  app/static/icon.png        화면 상단·브라우저 탭
  packaging/icon.icns        Mac 앱
  packaging/icon.ico         Windows 앱
  packaging/icon-1024.png    큰 그림
원본 로고: packaging/logo-source.png
"""
import os
import shutil
import subprocess
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageOps

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
S = 4                      # 4배로 그리고 줄여서 가장자리를 부드럽게
N = 1024 * S
M = 100                    # 바깥 여백


def draw():
    """흰 둥근 사각형 위에 회사 로고(logo-source.png: 흰 바탕의 검은 그림)를 올린다."""
    img = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    m, r = M * S, 190 * S                             # Mac 아이콘 격자: 824px 정사각형
    sh = Image.new("RGBA", (N, N), (0, 0, 0, 0))
    ImageDraw.Draw(sh).rounded_rectangle([m, m + 14 * S, N - m, N - m + 14 * S], r, fill=(10, 20, 45, 90))
    img.alpha_composite(sh.filter(ImageFilter.GaussianBlur(20 * S)))
    ImageDraw.Draw(img).rounded_rectangle([m, m, N - m, N - m], r, fill=(255, 255, 255, 255),
                                          outline=(222, 225, 234, 255), width=6 * S)
    ink = ImageOps.invert(Image.open(os.path.join(HERE, "logo-source.png")).convert("L"))
    ink = ink.crop(ink.point(lambda v: 255 if v > 40 else 0).getbbox())
    h = 620 * S
    ink = ink.resize((round(ink.width * h / ink.height), h), Image.LANCZOS)
    img.paste((8, 13, 15, 255), ((N - ink.width) // 2, (N - h) // 2), ink)
    return img.resize((1024, 1024), Image.LANCZOS)


def main():
    img = draw()
    img.save(os.path.join(HERE, "icon-1024.png"))
    # 화면용은 여백 없이 (작게 보여도 또렷하게)
    img.crop((M, M, 1024 - M, 1024 - M)).resize((256, 256), Image.LANCZOS).save(os.path.join(ROOT, "app", "static", "icon.png"))
    img.save(os.path.join(HERE, "icon.ico"), sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = os.path.join(HERE, "icon.iconset")
        os.makedirs(iconset, exist_ok=True)
        for sz in (16, 32, 128, 256, 512):
            img.resize((sz, sz), Image.LANCZOS).save(os.path.join(iconset, f"icon_{sz}x{sz}.png"))
            img.resize((sz * 2, sz * 2), Image.LANCZOS).save(os.path.join(iconset, f"icon_{sz}x{sz}@2x.png"))
        subprocess.check_call(["iconutil", "-c", "icns", iconset, "-o", os.path.join(HERE, "icon.icns")])
        shutil.rmtree(iconset)
    print("아이콘을 만들었습니다.")


if __name__ == "__main__":
    main()
