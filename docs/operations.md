# Operacje i wdrożenie

## Charakterystyka runtime

EDO Calculator jest bezstanową aplikacją JVM/Ktor nasłuchującą na porcie 8080. Nie wymaga bazy danych, wolumenów ani sekretów. Jedyny zapis runtime to odtwarzalny cache klienta HTTP w `/tmp/edo-calculator/http-cache`.

Obraz jest budowany przez Jib na wieloarchitekturnym `gcr.io/distroless/java21-debian13:nonroot`, działa jako `65532:65532` i nie zawiera powłoki, `curl` ani menedżera pakietów. Nie definiuje Docker `HEALTHCHECK`.

## Niezmienny obraz

CI publikuje tag `sha-<krótki-commit>` i kompatybilnościowy `latest`. Produkcja powinna rozwiązać zaakceptowany obraz do digestu manifestu i zapisać pełną referencję:

```text
ghcr.io/krbob/edo-calculator@sha256:<64 znaki szesnastkowe>
```

Przykładowy fragment Compose wymaga jawnego ustawienia tej wartości:

```yaml
services:
  edo-calculator:
    image: ${EDO_CALCULATOR_IMAGE:?ustaw obraz ghcr.io/krbob/edo-calculator@sha256:<digest>}
    restart: unless-stopped
    environment:
      TZ: Europe/Warsaw
    ports:
      - "127.0.0.1:8080:8080"
```

`TZ` ujednolica czas procesu i logów. Reguły biznesowe i tak jawnie używają `Europe/Warsaw`.

## Reverse proxy i probe'y

WebUI działa na tym samym porcie: dokument pod `/`, pliki statyczne pod `/ui/*`,
a obliczenia pod `/v1/*`. Reverse proxy powinno przekazywać te ścieżki bez zmiany prefiksu
na jednej domenie. Aplikacja jest przeznaczona do serwowania z korzenia domeny, nie z podkatalogu.
Nie wymaga dodatkowego kontenera ani CORS. Katalog emisji jest częścią obrazu;
jego aktualizacja wymaga przebudowania i wdrożenia nowego obrazu.

Przy lokalnym uruchomieniu błąd TLS `PKIX path building failed` podczas połączenia z GUS
oznacza problem z łańcuchem zaufania używanego JDK. Sprawdź i zaktualizuj magazyn CA danej
instalacji Javy; można też wskazać osobny zaufany magazyn przez `javax.net.ssl.trustStore`.
Nie wyłączaj weryfikacji certyfikatów. Pierwszy okres EDO nie odpytuje GUS, dlatego jego
poprawna wycena nie potwierdza działania TLS do zewnętrznego dostawcy.

| Ścieżka | Znaczenie | Sukces | Uwagi |
|---|---|---|---|
| `/healthz` | liveness procesu | `200 text/plain`, `ok` | nie odpytuje zależności |
| `/readyz` | gotowość lokalnego grafu DI | `200 text/plain`, `ready` | celowo nie odpytuje GUS |
| `/metrics` | scrape Prometheus | `200 text/plain` | tylko prywatna sieć monitoringu |

Brak GUS w readiness jest zamierzony: chwilowa awaria zewnętrznego dostawcy nie powinna wyłączać wszystkich replik. Gotowość nie gwarantuje więc, że zimne zapytanie wymagające CPI zakończy się sukcesem.

Traefik może wykonywać healthcheck usługi bez narzędzi wewnątrz obrazu:

```yaml
labels:
  - traefik.http.services.edo.loadbalancer.server.port=8080
  - traefik.http.services.edo.loadbalancer.healthcheck.path=/readyz
  - traefik.http.services.edo.loadbalancer.healthcheck.interval=10s
  - traefik.http.services.edo.loadbalancer.healthcheck.timeout=3s
```

Publiczny router nie powinien dopuszczać `/metrics`. Błędy wygenerowane przez proxy nie są odpowiedziami aplikacji i nie muszą zawierać jej JSON-u błędu ani `X-Request-ID`.

## GUS i warstwy cache

Usługa korzysta z `https://api-sdp.stat.gov.pl` bez klucza API. Dane przechodzą przez dwie warstwy cache:

1. Ktor `HttpCache` zapisuje odpowiedzi transportowe w `/tmp/edo-calculator/http-cache` zgodnie z nagłówkami HTTP.
2. Cache domenowy przechowuje znormalizowane dane roku w pamięci procesu. Kompletne lata historyczne nie wygasają; dane bieżące lub niekompletne są ponownie oceniane wraz z upływem czasu i mają bazowy TTL jednej godziny.

Cache domenowy nie jest rozgrzewany podczas startu. Jeśli odświeżenie nie powiedzie się, istniejący wpis może zostać użyty jako `stale_fallback`. Po restarcie oba cache mogą być zimne, a pierwsze złożone zapytanie może być wyraźnie droższe.

Po nieudanym odświeżeniu istniejącego wpisu kolejne próby dla tego samego atrybutu
i roku są wstrzymane na minutę. Odczyty w tym czasie korzystają z danych cache
i są liczone jako `stale_fallback`; data udanego pobrania nie jest zmieniana.
Zapobiega to ponawianiu tego samego nieudanego pobrania dla każdego miesiąca
w jednej serii oraz przez żądania oczekujące na ten sam wpis. Po minucie następny
odczyt ponownie próbuje odświeżenia. Anulowanie żądania nadal przerywa pracę,
a brak wpisu lub wymaganego miesiąca nadal kończy się błędem.

Od danych za 2026 rok integracja GUS korzysta z endpointu zmiennych: zmienna `305`,
przekrój `1722` (specjalne agregaty COICOP 2018). Wybiera pozycję towarów i usług
ogółem `14916914` oraz gospodarstw domowych ogółem `6902025`, z miarą `2` (m/m)
lub `5` (r/r). Jest to ten sam wskaźnik ogółem co w szczegółowym przekroju `1698`,
ale odpowiedź jest znacznie mniejsza: we wrześniu 2026 ok. 100 KB na miesiąc,
zamiast wielu stron po ok. 2,3 MB. Stronicowanie zaczyna się od `page=0`.
Metadane przekrojów są dostępne w [API GUS](https://api-sdp.stat.gov.pl/api/1.1.0/variable/variable-meta?id-zmiennej=305&lang=pl).
Dla roku uruchamiane są odczyty miesięcy, ograniczone wspólnym limitem 5 żądań
na sekundę i 5 równoległych wywołań. Odpowiedzi nadal przechodzą walidację
kompletności okresów; brak danych nie jest zastępowany zerową inflacją.

## Timeouty i retry

| Odcinek | Budżet |
|---|---:|
| Pojedyncze połączenie EDO → GUS | connect 2 s |
| Pojedyncza odpowiedź/socket GUS | 3 s |
| Cała operacja domenowa EDO | 8 s |
| Zalecany timeout klienta | więcej niż 8 s; Portfolio używa 10 s |

Retry obejmuje wyłącznie odpowiedzi `429` i `5xx`, maksymalnie trzy próby. Bazowe opóźnienia wynoszą 100 i 200 ms; poprawne `Retry-After` jest respektowane do limitu jednej sekundy. Timeouty transportowe i błędy nieretryowalne nie są ponawiane.

Przekroczenie budżetu, awaria dostawcy lub brak CPI zwracają `503` z kodem odpowiednio `CPI_PROVIDER_UNAVAILABLE` albo `CPI_DATA_UNAVAILABLE` i `retryable=true`. Klient powinien stosować ograniczony backoff, a nie ciasną pętlę retry.

## Metryki i logi

Najważniejsze serie Prometheus:

- `edo_http_server_requests_seconds` — timer HTTP z etykietami `method`, `route` i `status`;
- `edo_http_responses_total` — odpowiedzi aplikacyjne według `status_class`, bez probe'ów i scrape;
- `edo_http_server_requests_active` — liczba aktywnych żądań;
- `edo_gus_fetch_seconds` — logiczne pobranie roku według atrybutu, endpointu i wyniku;
- `edo_gus_cache_requests_total` — `hit`, `load`, `stale_fallback`, `load_error`, `cancelled`;
- `edo_gus_retries_total` — retry według `rate_limited` lub `server_error`;
- standardowe serie JVM Micrometera.

Klasy odpowiedzi `1xx`, `2xx`, `3xx`, `4xx`, `429`, `5xx`, `other` oraz wszystkie
skończone kombinacje wyników GUS są rejestrowane z zerem przed ruchem. `429` nie
jest ponownie liczone w `4xx`. Do alertów błędów używaj `edo_http_responses_total`:
szczegółowy timer route/status powstaje dopiero przy żądaniu i `rate()` może pominąć
pierwszą obserwację nowej serii. Każdy licznik wymaga odczytu zerowej próbki przed
zdarzeniem; nie odtwarza błędów sprzed rozpoczęcia zbierania metryk.

Przykładowe zapytania:

```promql
sum by (route, status) (rate(edo_http_server_requests_seconds_count[5m]))
histogram_quantile(0.95, sum by (le, route) (rate(edo_http_server_requests_seconds_bucket[5m])))
sum by (result) (rate(edo_gus_cache_requests_total[5m]))
```

Nieznane trasy są agregowane do ograniczonej etykiety, a niestandardowe metody do `OTHER`. `/metrics` nie jest rejestrowane przez timer ani access log. `/healthz` i `/readyz` również są wyciszone w access logu.

Bezpieczny wejściowy `X-Request-ID` jest zachowywany; brakujący albo niepoprawny identyfikator jest zastępowany UUID i trafia do MDC logów jako `requestId`.

## Alerty katalogu emisji

Workflow **Refresh EDO catalog** codziennie sprawdza oficjalne listy emisyjne PDF.
Błąd wymaganego dokumentu oznacza nieudany run i pozostawienie całego poprzedniego katalogu.
Log wskazuje serię, adres źródła i powód błędu. Katalog w działającym obrazie pozostaje
dostępny; nie jest zastępowany pustymi danymi. Nowy obraz powstaje po zmianie danych
i udanym CI, a nie po każdym sprawdzeniu.

Na koncie właściciela harmonogramu w [ustawieniach powiadomień GitHub](https://github.com/settings/notifications)
należy włączyć **System → Actions → Email → Failed workflows only**.
Powiadomienia harmonogramu GitHub kieruje do użytkownika, który go utworzył, ostatnio
zmienił jego cron albo ponownie włączył workflow. Autor i osoba scalająca konfigurację
powinni odpowiadać oczekiwanemu odbiorcy. Szczegóły opisuje
[dokumentacja GitHub](https://docs.github.com/en/actions/concepts/workflows-and-actions/notifications-for-workflow-runs).
Samo obserwowanie repozytorium nie zastępuje ustawienia powiadomień Actions.

Po alercie sprawdź pierwszy nieudany krok. Dla błędu parsera popraw reguły odczytu i dodaj
list emisyjny PDF do testów; dla awarii sieci ponów **Refresh EDO catalog** przez **Run workflow**.
Jeśli PR został już scalony, a publikacja obrazu nie powiodła się, ponów nieudane zadanie
publikacji w **CI Pipeline** albo uruchom ten workflow ręcznie na `main`.
Jeśli CI katalogowego PR ma stan `action_required`, sprawdź różnice w `series.json`
i wybierz **Approve workflows to run** na stronie PR. Po sukcesie wymaganego
`ci-required` scal PR. Push na `main` po ręcznym scaleniu uruchomi publikację obrazu.
Konfigurację bezobsługowych aktualizacji opisuje [dokumentacja katalogu serii](development.md#webui-i-katalog-serii).
Udany run bez zmiany katalogu nie publikuje ponownie obrazu. Wynik ostatniej kontroli
jest widoczny w Actions; daty w snapshotcie nie są codziennym sygnałem działania automatu.

## Pamięć JVM

Repozytorium nie narzuca runtime `-Xmx` ani limitu pamięci kontenera. `org.gradle.jvmargs` dotyczy wyłącznie procesu budowania. JVM może zachować rozszerzony heap po dużej odpowiedzi GUS, mimo że ilość żywych danych po GC jest dużo mniejsza.

Przed ustawieniem limitu należy obserwować co najmniej:

- RSS oraz peak kontenera;
- `jvm_memory_used_bytes` według obszaru;
- `jvm_gc_live_data_size_bytes`;
- czas i liczbę GC;
- liczbę `503` oraz czas `edo_gus_fetch_seconds`.

`JAVA_TOOL_OPTIONS` i limit kontenera należy dobrać po teście zimnego cache i zapytania obejmującego dane od 2026 roku. Zbyt niski limit może zamienić przejściowy peak w OOM.

## Bezpieczeństwo i rollout

API nie ma uwierzytelnienia, ponieważ udostępnia wyłącznie obliczenia bez operacji zapisu. Warstwa wdrożeniowa odpowiada za TLS, ograniczenie `/metrics`, ewentualne limity ruchu i kontrolę sieci.

Minimalna procedura wydania:

1. Poczekaj na zielone testy, skany obrazu i publikację wieloarchitekturną.
2. Zapisz digest manifestu opublikowanego obrazu.
3. Zmień referencję Compose na nowy digest i odtwórz usługę.
4. Sprawdź `/healthz`, `/readyz` i deterministyczną wycenę z pierwszego okresu.
5. Wykonaj pojedynczy canary wymagający GUS i sprawdź metryki `503`, retry oraz pamięci.
6. W razie regresji wróć do poprzedniego digestu; aplikacja nie wymaga migracji danych.
