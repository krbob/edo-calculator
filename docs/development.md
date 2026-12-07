# Rozwój i utrzymanie

## Wymagania

- JDK 21;
- Node.js 24+ tylko do testów WebUI (bez instalacji pakietów npm);
- Docker tylko do budowy lub uruchamiania obrazu;
- połączenie z Maven Central podczas pierwszego rozwiązania zależności.

Projekt zawsze uruchamia Gradle przez dołączony wrapper.

## Struktura

| Moduł | Zależności i odpowiedzialność |
|---|---|
| `core` | czas biznesowy, fabryka JSON i wspólne moduły DI |
| `client` | niezależna infrastruktura klienta HTTP, timeout, cache, retry i limiter |
| `domain` | zależy od `core`; zawiera use case'y oraz modele bez routingu Ktor |
| `inflation-gus` | zależy od `core`, `client` i `domain`; implementuje port CPI przez GUS |
| projekt główny | składa moduły w aplikację Ktor i udostępnia HTTP, logi oraz metryki |

Reguły finansowe powinny pozostawać w `domain`, szczegóły GUS w `inflation-gus`, a routing jedynie parsować wejście i mapować wynik.

## Najczęstsze komendy

Uruchomienie aplikacji:

```bash
./gradlew run
```

Testy, analiza statyczna i artefakty JVM:

```bash
./gradlew test detekt assemble
node --test scripts/web-model.test.mjs
python3 scripts/test-edo-catalog.py
python3 scripts/test-catalog-publish.py
```

Sprawdzenie układu dokumentacji, lokalnych linków i bezpiecznych przykładów obrazów:

```bash
python3 scripts/validate-docs.py
```

Lokalny obraz dla architektury hosta:

```bash
./gradlew jibDockerBuild --image=edo-calculator:local
docker run --rm -p 8080:8080 edo-calculator:local
```

Agregowany CycloneDX 1.6 SBOM zależności produkcyjnych:

```bash
./gradlew cyclonedxBom
```

Plik powstaje w `build/reports/cyclonedx/edo-calculator.cdx.json`. Nie zawiera zależności testowych ani losowego numeru seryjnego, a `metadata.timestamp` jest normalizowany do epoki, dzięki czemu wynik dla tego samego źródła jest powtarzalny.

## Zależności

Wersje bezpośrednich zależności są zapisane w katalogu wersji Gradle. Zależności
przechodnie rozwiązuje Gradle podczas budowania, więc aktualizacja wersji nie
wymaga regenerowania osobnych lockfile'ów.

Wrapper ma zapisany SHA-256 dystrybucji i włączoną walidację URL. Jawny toolchain wymusza Java 21 we wszystkich modułach.

## OpenAPI jako źródło kontraktu

[`openapi/edo-calculator-v1.yaml`](../openapi/edo-calculator-v1.yaml) jest jedynym reference API. README i dokumenty tematyczne nie powinny kopiować pełnych tabel parametrów ani dynamicznych odpowiedzi GUS.

Przy zmianie API należy:

1. zmienić najpierw implementację i OpenAPI;
2. zaktualizować testy routingu oraz `OpenApiContractTest`;
3. dla nowego przykładu wybrać deterministyczny przypadek pierwszego okresu, niewymagający GUS;
4. uruchomić `./gradlew test detekt assemble`;
5. ocenić kompatybilność aliasów legacy i klienta Portfolio.

`OpenApiContractTest` pilnuje listy tras, parametrów, statusów, modeli serializacji, enumów, ograniczeń dziesiętnych oraz statycznych przykładów. Nie należy dodawać do kontraktu odpowiedzi zależnych od bieżącej daty ani aktualnej publikacji GUS.

Jeśli potrzebny jest zewnętrzny generator klienta, jego obraz musi być przypięty digestem zaakceptowanej wersji, na przykład przez zmienną:

```bash
export OPENAPI_GENERATOR_IMAGE='openapitools/openapi-generator-cli@sha256:<zatwierdzony-digest>'
docker run --rm -v "$PWD:/local" "$OPENAPI_GENERATOR_IMAGE" generate \
  -i /local/openapi/edo-calculator-v1.yaml \
  -g kotlin \
  -o /local/build/generated/edo-client
```

Katalog `build/` jest ignorowany i wygenerowanego klienta nie należy commitować.

## WebUI i katalog serii

Strona `/` i zasoby `/ui/*` są serwowane z `src/main/resources/web` przez Ktor.
Interfejs używa natywnych modułów JavaScript oraz istniejących obliczeń `/v1`; nie ma etapu
budowania frontendu, CDN ani dodatkowych zależności runtime. OpenAPI pozostaje kontraktem API
obliczeniowego. Ten sam snapshot `series.json` jest dostępny przez wersjonowany endpoint
`GET /v1/edo/series` opisany w OpenAPI. Konsument zapisuje wybrane warunki u siebie;
aktualizacja katalogu nie powinna automatycznie nadpisywać parametrów istniejących inwestycji.

Formularz wymaga całkowitej liczby obligacji i przekazuje kapitał nominalny jako dokładny tekst
dziesiętny. Kwoty z API są formatowane bez konwersji do `Number`; liczby zmiennoprzecinkowe są
używane jedynie do geometrii wykresu. Historia kończy się najpóźniej w dniu zapadalności.
Zmiana formularza usuwa poprzedni wynik i anuluje stare żądanie, aby nie pokazywać wyceny
nieaktualnych parametrów. Data domyślna używa strefy `Europe/Warsaw`.

Katalog zawiera wyłącznie zweryfikowane warunki oficjalnego serwisu
[Obligacji Skarbowych](https://www.obligacjeskarbowe.pl/listy-emisyjne).
Po przebudowie serwisu w grudniu 2026 importer pobiera indeks bieżących i zapadłych emisji
z publicznego API `treasury-bond-issue-filter-options`, rozwiązuje identyfikator przez
`treasury-bond-issue-search` i odczytuje warunki z listu emisyjnego PDF. Używa identyfikatora
z indeksu, ponieważ część identyfikatorów różni się od symbolu obligacji.
`sourceUrl` każdego wpisu wskazuje dokładny PDF; historyczne linki ofertowe zostały zastąpione
po ponownej weryfikacji warunków. Obliczenia nadal korzystają z CPI GUS na backendzie.
Odświeżenie snapshotu wymaga Pythona 3.9+, `pdftotext` i dostępu do internetu.
Zainstaluj `poppler-utils` na Linuxie (`sudo apt-get install poppler-utils`) lub `poppler`
na macOS (`brew install poppler`), a następnie uruchom:

```bash
python3 scripts/update-edo-catalog.py
```

Domyślny zakres to emisje od 2017 roku do bieżącego miesiąca; można podać `--from-year 2024`.
Skrypt wykonuje najwyżej dwa żądania jednocześnie. Sprawdza symbol emisji w metadanych i treści
listu, pełne daty sprzedaży oraz jawne wartości stopy pierwszego okresu i marży kolejnych okresów.
Daty odczytuje z listu i sprawdza ich poprawność, kolejność i zgodność z miesiącem emisji;
nie zakłada sprzedaży przez cały miesiąc (EDO0230 i EDO0234 kończą ją 28 lutego).
Nie korzysta z symboli obligacji wymienionych tylko jako wykupywane w drodze zamiany ani z marży
pierwszego okresu występującej w starszych listach. Niejednoznaczne lub niezgodne daty w źródle
są błędem, a nie podstawą do zgadywania. Dwa udokumentowane wyjątki dla EDO0728 i EDO0134
obejmują wyłącznie konkretny symbol, URL dokumentu i dokładne brzmienie klauzuli.
[Oryginalne PDF-y, uzasadnienie i sumy kontrolne](../scripts/fixtures/edo-catalog/README.md)
są częścią testów regresji. Błąd bieżącej lub wcześniej zapisanej serii przerywa
całą aktualizację bez nadpisania pliku. Nieznane, niedostępne serie archiwalne są raportowane
i pomijane przy pełnym odświeżeniu. Błędy sieci, `429` i `5xx` mają najwyżej trzy próby;
błędy parsowania i `404` nie są ponawiane w tym samym uruchomieniu.

Tryb `--daily` sprawdza bieżącą i poprzednią emisję oraz najstarszą serię z katalogu jako
kontrolę starszego formatu listów. Uzupełnia też miesiące pominięte od ostatniej zapisanej emisji.
Każdy odczyt tego trybu jest wymagany: nawet częściowy błąd kończy proces kodem `1`
i zachowuje cały poprzedni plik. Opcja `--output /tmp/series.json` pozwala sprawdzić kopię katalogu.

Brak zmian warunków oznacza brak zapisu pliku, także przy kolejnym dniu weryfikacji.
`verifiedAt` opisuje datę zapisania zweryfikowanych warunków danej serii, a `updatedAt` ostatnią
zmianę katalogu. Wynik najnowszej kontroli jest w GitHub Actions. Same daty nie powodują
commita ani publikacji obrazu. Przed ręcznym zatwierdzeniem przejrzyj diff `series.json`
i uruchom testy. Katalog nie odświeża się podczas startu aplikacji.

Workflow [Refresh EDO catalog](../.github/workflows/catalog.yml) działa codziennie o 07:17 UTC
(08:17 zimą i 09:17 latem w Polsce) i na żądanie przez `workflow_dispatch`.
Zmiana katalogu tworzy lub aktualizuje PR z gałęzi `automation/edo-catalog`.
Automat czeka na `ci.yml` uruchomione zdarzeniem `pull_request` dla numeru PR i jego SHA.
Po zielonym CI scala wyłącznie zmianę `series.json`, ponownie sprawdzając SHA.
Scalenie za pomocą `GITHUB_TOKEN` nie wyzwala zdarzenia `push` dla CI, więc automat
uruchamia `ci.yml` na `main` i czeka na publikację obrazu dla scalonego commita.

Aby PR przechodził CI bez ręcznej zgody, ustaw sekret repozytorium `CATALOG_PR_TOKEN`
na fine-grained PAT dla tego repozytorium z uprawnieniami **Contents** i **Pull requests**
w trybie **Read and write**. Tylko krok tworzący gałąź i PR korzysta z tego sekretu.
Bez niego ten krok używa `GITHUB_TOKEN` i wymaga ustawienia **Actions → General →
Workflow permissions → Allow GitHub Actions to create and approve pull requests**.
GitHub wymaga wtedy ręcznej zgody na CI nowego lub zaktualizowanego PR.
Pozostałe kroki używają `GITHUB_TOKEN` z uprawnieniami określonymi w workflow.
Błąd parsowania, CI, scalania lub publikacji przerywa workflow. Konfigurację powiadomień
opisuje [instrukcja operacyjna](operations.md#alerty-katalogu-emisji).

Tokeny wizualne w `web/vendor` to niezmieniony snapshot `stock-ecosystem-ui` v1.0.1
z repozytorium `stock-analyst-ui`, rewizja `fd1295a60c61e54e9523661a9ae2713680d185d0`.
Test JavaScript sprawdza SHA-256 względem dołączonego manifestu.

Testy JVM sprawdzają serwowanie zasobów i zachowanie błędów API. Testy Node obejmują walidację,
precyzję kwot, rocznicę zakupu, zapadalność, datę warszawską i spójność katalogu. Testy Pythona
sprawdzają ekstrakcję i parser na lokalnych listach emisyjnych PDF i nie korzystają z internetu;
wymagają `pdftotext`, instalowanego także w obu workflow CI. Przy zmianach widoku
sprawdź także formularz, wykres i komunikaty błędów w przeglądarce, na szerokim i wąskim ekranie.

## Integracja z Portfolio

Portfolio korzysta wyłącznie z wersjonowanych tras `/v1` i przechowuje sprawdzony snapshot kontraktu EDO w `apps/api/contracts/upstream/edo-calculator-v1.yaml` własnego repozytorium. Snapshot jest celowo niezależny od sąsiedniego checkoutu.

Po zmianie kontraktu konsumowanego przez Portfolio trzeba w jego repozytorium:

1. skopiować dokładny OpenAPI z zaakceptowanego commita EDO;
2. zaktualizować rewizję źródłową i SHA-256 w `upstream-contracts.properties`;
3. uruchomić `./gradlew clean checkUpstreamContracts generateUpstreamContracts test detekt build` w `apps/api`;
4. przejrzeć mapowania klienta i testy konsumenckie.

Zmiany wyłącznie opisowe można odłożyć do następnego świadomego upgrade'u snapshotu, ale nie należy przedstawiać starego pliku jako bieżącego kontraktu producenta.

## CI i publikacja

Workflow `.github/workflows/ci.yml` ma dwa etapy:

1. `test` — sprawdza dokumentację i lockfile, uruchamia testy/detekt/assemble, weryfikuje powtarzalność SBOM, skanuje zależności i system obrazu, buduje kontener oraz wykonuje deterministyczny smoke;
2. `publish` — po zielonym pushu lub `workflow_dispatch` na `main` publikuje manifesty `amd64` i `arm64` do GHCR.

Rzeczywisty GUS jest sprawdzany osobnym `Live GUS canary (non-blocking)`. Jego chwilowa awaria jest widoczna w runie, ale nie blokuje publikacji zweryfikowanego obrazu.

Publikowane są tagi `sha-<krótki-commit>` i `latest`. Tag SHA ułatwia identyfikację źródła, lecz środowisko produkcyjne powinno zapisać digest manifestu zwrócony przez rejestr.

Skany Trivy blokują naprawialne podatności `HIGH` i `CRITICAL`. SBOM jest artefaktem CI przechowywanym przez 14 dni. Akcje GitHub, wersja skanera i bazowy obraz Jib są przypięte.

## Renovate

Renovate dziedziczy wspólną miesięczną politykę ekosystemu. Pierwszego dnia miesiąca
tworzy maksymalnie pięć PR-ów zależności jednocześnie, a GitHub wykonuje squash merge
każdego z nich od razu po zielonym wymaganym CI. Wszystkie rodzaje aktualizacji —
również major, Gradle, GitHub Actions, skaner i obraz bazowy — są objęte tą samą
polityką. Wydania z wiarygodnym timestampem dojrzewają przez siedem dni, a branche są
rebase'owane tylko przy konflikcie. Osobne PR-y `vulnerabilityAlerts` są wyłączone,
ponieważ omijają harmonogram; podatne zależności pozostają częścią zwykłej
miesięcznej aktualizacji.

CI każdego PR-a zależności sprawdza lockfile, pełne testy, SBOM i oba skany
podatności. Aktualizacja digestu obrazu bazowego przechodzi również smoke kontenera.

## Utrzymanie dokumentacji

| Informacja | Źródło prawdy |
|---|---|
| Endpointy, parametry, odpowiedzi, błędy | `openapi/edo-calculator-v1.yaml` |
| Reguły finansowe i limity | kod `domain` oraz `docs/calculation-model.md` |
| Timeouty, retry, cache | kod `client`/`inflation-gus` oraz `docs/operations.md` |
| Wersje narzędzi i zależności | wrapper, `libs.versions.toml`, workflow i lockfile |
| Obraz produkcyjny | digest zapisany w konfiguracji wdrożenia |

Nie należy wpisywać do dokumentacji odpowiedzi „na dziś”, bieżących wartości CPI ani digestu przyszłego wydania. Takie dane szybko tracą aktualność.
