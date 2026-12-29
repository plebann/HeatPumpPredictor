# Design: automatyczna korekta prognozy energii na podstawie accuracy

Date: 2026-12-29
Status: approved (approach + design confirmed in conversation)

## Intent and why

Integracja HeatPumpPredictor od PR #8 (`feat(forecast): evaluate energy forecast accuracy`)
liczy globalną dokładność prognoz energii (EWMA `P/A × 100%`, `ForecastValidationManager.energy_accuracy`)
i wystawia ją jako sensor diagnostyczny. Dziś accuracy jest tylko obserwacją — brief z 2026-11-07
wprost zapowiadał korektę jako osobną, przyszłą funkcję. Ta funkcja nią jest: zwracana prognoza
energii ma być automatycznie modyfikowana o połowę odchylenia accuracy od 100%, żeby prognoza
zbliżała się do rzeczywistego zużycia pompy ciepła.

## Zasada korekty

Przy każdym wywołaniu serwisu `heat_pump_predictor.calculate_forecast_energy`:

```
mnożnik = 1 + (100 − accuracy) / 200
```

gdzie `accuracy` to bieżąca globalna accuracy EWMA (`overall_p / overall_a × 100%`).

Przykłady (potwierdzone z użytkownikiem):
- accuracy 76% → mnożnik 1,12 (+12%) — niedoszacowanie, podbijamy
- accuracy 105% → mnożnik 0,975 (−2,5%) — przeszacowanie, zbijamy

accuracy < 100% oznacza niedoszacowanie (`P < A`), więc mnożnik > 1 jest zgodny kierunkowo.

## Decyzje

1. **Limiter mnożnika ±20% — clamp do `[0.8, 1.2]`.** (decyzja agenta, zaakceptowana)
   Chroni przed skokami przy szumnych danych (np. jedna nietypowa noc grzewcza
   wysyłająca accuracy na ~40% i dająca +30%). Przykłady użytkownika mieszczą się w limicie.

2. **Opcja w config flow, domyślnie włączona.** (decyzja agenta, zaakceptowana)
   Nowa opcja `accuracy_correction` (bool, default `true`). Użytkownik może ją wyłączyć.

3. **Brak accuracy → brak korekty.** Gdy `energy_accuracy()["accuracy"]` to `null`
   (< 3 zweryfikowane oceny, brak danych, inna_encja_energii niż bieżąca), mnożnik = 1.0
   i korekty nie ma.

4. **Pole addytywne w odpowiedzi.** Serwis zwraca dodatkowe pole `correction_applied`
   (mnożnik po clampowaniu lub `null`, gdy korekty nie było). Zgodnie z
   `BACKWARD_COMPATIBILITY.md` — zmiany tylko addytywne, istniejące pola i kształt
   odpowiedzi bez zmian.
   - **Semantyka (decyzja agenta po builder check):** `null`, gdy opcja wyłączona
     lub accuracy to `null`; w przeciwnym razie wyliczony (po clampowaniu) mnożnik,
     **w tym dokładnie `1.0`** (np. accuracy == 100%). Automatyki rozróżniają więc
     „korekta niedostępna" (`null`) od „korekta tożsamościowa" (`1.0`).
   - **Pozycja (decyzja agenta):** pole na poziomie słownika zwracanego z handlera
     serwisu, nie w `ForecastEnergyResult.as_response()` — dzięki temu istniejący
     test ścisłego kształtu kalkulatora (`test_forecast_energy_calculator.py`)
     zostaje nietknięty.
   - Skalowanie surowych wartości przed istniejącym zaokrągleniem do 3 miejsc;
     „suma zgadza się z godzinami" znaczy spójność methodologii, nie dokładnej
     równości (suma jest dziś zaokrąglana z surowej sumy godzin).

5. **Korekta skaluje sumę i godziny.** Mnożnik stosowany jest tanto do `total_energy_kwh`,
   jak i do `energy_kwh` każdej godziny w odpowiedzi, żeby suma zgadzała się z godzinami.

6. **Zakres: tylko odpowiedź serwisu.** Zapis do walidacji (`async_record_energy_forecast`)
   dzieje się w handlerze serwisu, więc korygowana prognoza to ta, która trafia do
   walidacji. Sensory `Scheduled Forecast` wołają `coordinator.async_calculate_forecast_energy`
   bezpośrednio — nie są liczone do accuracy (istniejące zachowanie) i nie dostają korekty.

7. **Pętla jest samostabilizująca.** Skorygowana prognoza trafia do walidacji → accuracy
   dąży do 100% → mnożnik dąży do 1.0. Zamierzony efekt, nie błąd.

## Goals

- Zmniejszyć systematyczny błąd prognozy energii (niedoszacowanie/przeszacowanie)
  przy użyciu już istniejącej, mierzonej accuracy.
- Zachować kontrakt serwisu (addytywność), zachować istniejące testy i zachowania.

## Non-goals

- Korekta per przedział horyzontu (koszyki accuracy) — użytkownik wybrał globalne accuracy.
- Korekta parametrów algorytmu (krzywa mocy, trend adjustment) — tylko mnożnik wyniku.
- Zmiana definicji accuracy, EWMA, progów (3 oceny, 0,2 kWh).
- Zmiana zachowania sensorów `Scheduled Forecast`.
- Zmiana retencji, walidacji, koszyków horyzontu.

## Anti-goals

- Korekta, która podwaja/liczy się wielokrotnie w jednym wywołaniu.
- Ciche zmienianie zachowania przy braku danych (mnożnik musi być jawny: 1.0 / `null`).
- Wprowadzanie stanu zależnego od `entry.data` vs `options` poza istniejącą ścieżką opcji.

## Constraints

-accuracy liczona jest per skonfigurowany `energy_entity`; korekta czyta ją z tego
  samego źródła, które zasila sensor diagnostyczny.
- Opcja trafia do `options` (nie `data`), zgodnie z istniejącym config flow.
- Korekta nie może psować zapisu do walidacji — kolejność: oblicz → skoryguj odpowiedź
  → (zapis do walidacji bierze skorygowaną wartość, bo dzieje się w handlerze serwisu).

## Approaches

Rozważone:

- **A (wybrana): korekta w handlerze serwisu, mnożnik z globalnej accuracy EWMA.**
  Minimalna zmiana w jednym miejscu (`__init__.py`), czyta istniejące `energy_accuracy`,
  skaluje odpowiedź. Trzymamy się wzorca „osobna funkcja" z briefu accuracy.
- B: korekta w `ForecastEnergyCalculator.calculate` — odrzucone: kalkulator nie wie o
  accuracy (to warstwa walidacji), łamałoby separację i istniejące testy kalkulatora.
- C: korekta per koszyk horyzontu — odrzucone przez użytkownika (chce globalne accuracy).
- D: korekta w `coordinator.async_calculate_forecast_energy` — odrzucone: to objęłoby
  też `Scheduled Forecast`, które dziś celowo nie są liczone do accuracy; zmieniłoby
  ich zachowanie bez prośby.

8. **Brak zapisu mnożnika do danych walidacji.** (decyzja agenta po builder check)
   Observation w `Store` nie dostaje nowego pola z mnożnikiem — zakres to zmiana
   samej odpowiedzi, perysalizacja pozostaje nietknięta (contract persistencji
   chroniony). Konsekwencja przyjęta świadomie: provenance korekty nie będzie
   possibleaudytowana z historii w przyszłości.

## What's left to the builder

- Exact placement of the correction inside the service handler (before/after
  `async_record_energy_forecast` — zapis ma dostać wartość spójną z odpowiedzi;
  rekomendacja: korygować wynik kalkulatora przed rejestracją, żeby walidacja
  mierzyła to, co faktycznie zwrócono).
- Nazwa klucza opcji i jej tłumaczenia (`strings.json`, `translations/`).
- Testy: mnożnik dla accuracy poniżej/ponżej 100%, clamp, brak accuracy, opcja wyłączona,
  addytywność pola `correction_applied`, skalowaniesumy i godzin.
- Aktualizacja dokumentacji (README, opisy sensora/serwisu) o istnieniu korekty.

## Open questions (resolved)

| Question | Answer |
|----------|--------|
| Globalne czy per koszyk accuracy? | Globalne (użytkownik) |
| Limiter mnożnika? | Clamp [0.8, 1.2] (decyzja agenta) |
| Opcja config? | Tak, `accuracy_correction`, default włączona (decyzja agenta) |
| Brak accuracy? | Mnożnik 1.0, brak korekty |
| Zakres? | Tylko odpowiedź serwisu; Scheduled Forecast bez zmian |
| `correction_applied` przy 1.0? | Zwracamy `1.0` (decyzja agenta) |
| Zapis mnożnika do Store? | Nie — poza zakresem, świadomie (decyzja agenta) |