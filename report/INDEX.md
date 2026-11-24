# report/ 안내 — 무엇이 지금 근거이고 무엇이 지난 기록인가 (2026-11-16 정리)

보고서를 쓸 때 **지금 전략의 근거**는 1번 표를, 바뀐 과정(회고)은 2·3번 표를 본다. 지난 기록도 지우지 않는다 — 결정이 어떻게 바뀌었는지가 회고 자료다.

## 1. 지금 전략의 근거 (11/16 기준)
| 파일 | 무엇 |
|---|---|
| **retrospective_notes.md** | **회고 뼈대: 사람·AI 역할, 결정 흐름(주인 질문 → Claude 근거 → 결정), 직관과 시행착오, 하지 않은 것, 의견이 달랐던 것, AI 활용 교훈** |
| objectivity_review_2026-11-16.md | 한 문서로 모은 전략과 근거 (요약표 + 0~18절) |
| 전략노트.md | 제출용 전략 노트 초안 (11/16 갱신) |
| strategy_research.md · strategy_backtest.md | 적응형 코스피 규칙(1,152개 조합)을 고른 근거 |
| backtest_overfit.md (+ preregistration_overfit.md) | 적응형 규칙 과적합 검정 — PBO 0.01, 유지 |
| backtest_rev_params.md · backtest_robustness.md | 역추세 10종목·21일, 몫 비율 55·25·20 |
| backtest_btc_ma2.md (+ preregistration_btc_ma.md, backtest_btc_ma.md, backtest_btc_weight.md) | 비트코인 현물 100일선·20% |
| backtest_dividend.md | 배당락 피하기 (시가배당률 ≥1%) |
| backtest_overlay_full.md/.csv (+ preregistration_overlay_full.md) | 막바지 선물 20% 2배 급락→롱 · 11/17 시작 (사전 등록 11) |
| backtest_robust_endgame.md (+ preregistration_robust_endgame.md) | 막바지 선물 강건성 (사전 등록 12) |
| backtest_stoploss.md (+ preregistration_stoploss.md) | 손절선 없음 (사전 등록 13) |
| backtest_alt_futures.md (+ preregistration_alt_futures.md) | 상품 BTCUSDT.P (사전 등록 14) |
| backtest_expand.md (+ preregistration_expand.md) | 11/19 손실 중 롱 확대 안 함 (사전 등록 15) |
| backtest_rank.md (+ preregistration_rank.md) | 11/24 마지막 4거래일 20등 안 목표, 수익만 — 선물 50%×3배 (사전 등록 16·16-1) |
| market_checks_2026-11-16.md | 비트코인 이평선 거리·반등 통계(비용 포함) 등 시장 점검 |
| backtest_ta.md (+ preregistration_ta.md) | 기술적 지표를 넣지 않는 근거 (사전 등록 10) |
| backtest_oos*.md (+ preregistration_oos/full/return/median/week.md) | 다른 배분이 낫다는 근거 없음 (사전 등록 1~5) |
| backtest_30y.md · backtest_30y_6d.md | 30년 전수 비교 (수익 − MDD) |

## 2. 지난 계획의 근거 (바뀌기 전 — 회고용)
| 파일 | 무엇 | 바뀐 이유 |
|---|---|---|
| backtest_options.md | 11/10 남은 3주 선택지, '2b + 막바지 선물' 채택 | 배분은 그대로, 막바지 선물은 11/16 재검증으로 바뀜 |
| backtest_endgame.md · backtest_endgame_grid.md/.csv · backtest_endgame_weights.md | 예전 막바지 계획(11/23~, 3배, 50일선 롱숏) — 기대값 0 근처 '복권' | 11/16 사전 등록 9·11 로 20% 2배 급락→롱 · 11/17 시작 |
| backtest_overlay.md/.csv (+ preregistration_overlay.md) | 사전 등록 9 (후보 54개) | 11 에서 후보를 280개로 넓혀 같은 결론 |
| backtest_competition.md/.csv · backtest_boost.md/.csv · backtest_3w.md | 채점 기준·막판 수익 올리기 탐색 | 같은 표본 1등이라 객관성 부족 → 사전 등록 검정으로 대체 |
| backtest_oos_constrained.md (+ preregistration_final_week.md) | 사전 등록 7 (마지막 주 제약) | 08:05 권고 철회 근거 |
| multi_market_backtest.md/.json · multi_market_experiment.md | 나스닥·코인 종목 고르기를 안 쓰는 근거 (11/10 당시 50일선) | 결론 그대로, 비트코인 기준만 100일선 |

## 3. 알려진 결함이 있는 결과 (숫자 인용 주의)
| 파일 | 결함 | 대신 볼 것 |
|---|---|---|
| backtest_final.md/.csv | 구간 수익을 시작 값으로 나눠 시작 때 낸 환전·매매 비용이 지워짐(03:10 발견, 분석 버그 3) | backtest_final_ma100.md · backtest_final_ma100_6d.md (고친 판) |
| backtest_oos*.md | 같은 버그가 있었으나 다시 돌리지 않음 — 지워진 비용은 대안 쪽에만 불리했어야 하므로 '근거 없음' 결론은 더 강해짐 | objectivity_review 6절 설명 |
