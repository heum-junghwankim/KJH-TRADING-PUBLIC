# 데이터 · 약관 고지와 제3자 코드 고지

README 에서 옮겨 온 원문입니다(README 에는 요약과 이 문서 링크만 둡니다).

## 데이터 · 약관 고지

- **KRX OpenAPI**(한국거래소 Open API): 일별 매매정보(유가증권 · 코스닥)를 본인 인증키로 받습니다. 데이터의 권리는 한국거래소에 있으며, 이용 약관 · 호출 한도 · 재배포 제한은 KRX 의 안내를 따르세요. **받은 원천 데이터와 DB 파일은 이 저장소에 올리지 않습니다**(`.gitignore`).
- **Yahoo · Daum · NAVER 의 비공식 엔드포인트**: 지수 대용 ETF 시세와 일부 보조 수집에 쓰입니다. 공식 API 가 아니라서 예고 없이 바뀌거나 막힐 수 있고, 각 사이트의 이용 약관이 적용됩니다. **개인 연구 목적의 소량 · 저빈도 호출만** 하세요.
- **KIND**(한국거래소 기업공시채널)에서 공개 자료를 받아 정리한 `.data/db/ref/*.csv` · `.data/krx/*.csv` 가 들어 있습니다(출처 URL · 확인 시각 열 포함). 갱신은 KIND 공개 화면에서 직접 받아 하세요.
- 인증키는 **개인 비밀**입니다. 환경변수 `KRX_OPENAPI_KEY` 또는 `.secret/krx_openapi_key` 파일(권한 600)에만 두고, 커밋 · 출력 · 채팅 붙여넣기를 하지 않습니다.

## 제3자 코드 고지

- **Auto VWAP**(`pinescript/VWAP/auto-vwap.pine`)의 *S&R Power Channel* 이식 블록은 ChartPrime 의 *Support and Resistance Power Channel [ChartPrime]* (Mozilla Public License 2.0, https://mozilla.org/MPL/2.0/)을 Pine v5 에서 v6 로 옮기고 수정한 것입니다. 원본 저작권(© ChartPrime) · 라이선스 고지는 파일 안에 그대로 있으며, 지우지 마세요.
- **MACD**(`pinescript/MACD/cm-ult-macd-mtf.pine`)는 TradingView 커뮤니티의 **ChrisMoody** 가 만든 *CM_Ult_MacD_MTF* 를 기반으로 하며, v2 업데이트에는 **@SKTennis** · **@creid58** 의 기여가 있습니다. 이 파일은 원작을 수정한 파생본이고 원 저작권은 원작자에게 있습니다. 파일 첫 줄에 출처 고지가 있습니다.
- 나머지 지표(Volume-Pressure-Tracker · Triple-Stochastic-Wave · RSI Divergence Lines · BBW) 파일에는 별도 원작 고지가 없습니다. 일반적으로 알려진 지표 정의(거래량 분할 · 스토캐스틱 · RSI 피벗 다이버전스 · 볼린저 폭)를 구현한 것이며, BBW 는 TradingView 의 기존 *Bollinger Bands %b* 소스를 참고해 폭 지표로 재구성했습니다. 특정 원작 코드와 겹치는 부분을 발견하면 이슈로 알려 주세요(고지를 보강합니다).
- 파이썬 의존 패키지(numpy · pandas · requests · duckdb · pyarrow · pytest)는 각자의 라이선스를 따릅니다.
