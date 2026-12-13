# Mac·Windows 앱 배포와 업데이트

## 처음 한 번: GitHub 준비
1. https://github.com 에 로그인(무료 계정) → **New repository** → 이름 예: `parts-reorder`
   - **Public(공개)** 를 권장: 앱이 토큰 없이 업데이트를 받습니다. (코드에는 비밀번호·API 키가 없습니다. 설정은 각 컴퓨터의 사용자 폴더에만 저장됩니다.)
   - Private(비공개)로 하면, 앱의 **설정 → 6. 앱 정보·업데이트**에 *Contents 읽기 전용* GitHub 토큰을 넣어야 업데이트를 받습니다.
2. 이 폴더를 저장소에 올립니다 (터미널에서, `<계정>`을 바꿔서):
   ```
   git init -b main
   git add .
   git commit -m "수리·악세사리 자동주문 1.0.0"
   git remote add origin https://github.com/<계정>/parts-reorder.git
   git push -u origin main
   ```

## 새 버전 배포 (매번)
1. `app/version.py` 의 `VERSION` 을 올립니다 (예: `1.0.0` → `1.0.1`).
2. 올리고 태그를 붙입니다:
   ```
   git commit -am "1.0.1: 바뀐 내용"
   git tag v1.0.1
   git push && git push --tags
   ```
3. GitHub **Actions** 탭에서 `release` 가 10분쯤 돌고 나면 **Releases** 에 파일이 올라갑니다:
   - `PartsReorder-1.0.1-mac.zip` — Mac 앱
   - `PartsReorder-1.0.1-windows-setup.exe` — Windows 설치 파일 (바탕화면 바로가기 포함)
   - `PartsReorder-1.0.1-windows.zip` — Windows 압축본 (설치 없이)
   - `app-code-1.0.1.zip/.json` — 앱 안 업데이트용
4. 이미 설치된 앱은 12시간 안에 상단에 **⬆ 새 버전** 이 뜨고, **설정 → 6 → 지금 업데이트** 한 번으로 바뀝니다.
   (설정·이력은 그대로. 실행기 자체를 바꾼 버전은 `LAUNCHER_API` 를 올리면 "새 설치 파일 받기"로 안내합니다.)

## 처음 설치
- **Mac**: zip을 풀고 `PartsReorder.app` 을 *응용 프로그램* 폴더로 옮깁니다.
  처음 열 때 "확인되지 않은 개발자" 경고가 나오면: *시스템 설정 → 개인정보 보호 및 보안* 맨 아래 **그래도 열기**.
- **Windows**: `…-windows-setup.exe` 실행. "Windows의 PC 보호" 창이 나오면 **추가 정보 → 실행**.
- 앱을 열면 브라우저에 화면이 뜹니다. 창이 따로 없고, 끌 때는 화면 오른쪽 위 **⏻ 종료**.
  앱 아이콘을 다시 누르면 화면만 다시 엽니다.

## 저장 위치 (업데이트·재설치해도 유지)
- Mac: `~/Library/Application Support/PartsReorder`
- Windows: `%APPDATA%\PartsReorder`

## 직접 빌드 (선택)
```
pip install pyinstaller          # Windows는: pip install pyinstaller tzdata
python packaging/build.py        # → release/ 폴더
python packaging/make_icon.py    # 아이콘을 바꿀 때만 (Pillow 필요)
```
