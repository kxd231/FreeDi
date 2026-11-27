# Polski ekran dla Q1 Pro

`patch_tft.py` tworzy z `screen_firmwares/q1_pro_stable_v2.09.tft` wersję, w której
język rosyjski jest zastąpiony polskim. Na liście języków zamiast „Русский” pojawia się
„Polski”; po jego wybraniu ekran mówi po polsku. Pozostałe języki zostają bez zmian.

Plik wynikowy powstaje lokalnie w `build/` i nie trafia do repozytorium: licencja
FreeDi nie pozwala rozpowszechniać zmienionego firmware'u ekranu. W repozytorium są
tylko skrypt i tłumaczenia (`pl_strings.json`).

Teksty są bez polskich znaków: fonty w firmware mają z nich tylko `ó`, więc dla
spójności nie ma też `ó`.

## Użycie

Wymaga Pythona 3.8+ (tylko biblioteka standardowa).

```sh
cd tools/tft_pl
python3 patch_tft.py selftest   # patch "zerowy" musi dać plik identyczny z oryginałem
python3 patch_tft.py patch      # -> build/q1_pro_stable_v2.09_pl.tft
python3 patch_tft.py patch -v   # z listą wszystkich podmian
python3 patch_tft.py dump -o tabela.json   # wszystkie teksty rosyjskie z odpowiednikami EN
```

Skrypt przyjmuje tylko plik o znanym SHA-256 i przed zmianą sprawdza obie sumy
nagłówków i sumę końcową. `patch` wypisuje teksty szersze od rosyjskiego i angielskiego
(w pikselach, według tabel fontów z pliku), czyli kandydatów do obcięcia na ekranie.

## Zmiana tłumaczeń

`pl_strings.json`: pole `ru` jest kluczem (dokładny tekst z firmware'u), `en` to tylko
kontekst, `pl` to tłumaczenie. Dozwolone są drukowalne znaki ASCII bez `"` i `\`;
`\r` łamie linię, jak w oryginale. Opcjonalne `"pad": "start" | "end" | "both"`
ustawia, po której stronie trafia dopełnienie krótszego tekstu.

Polski tekst nie może być dłuższy (w bajtach) od rosyjskiego. Rosyjski ma 2 bajty na
literę, więc zapas zwykle jest duży; za długi tekst kończy się błędem.

## Jak to działa

Firmware to skompilowany projekt TJC (edytor 1.66). Kod ekranu to łańcuch bloków
`[u32 długość][instrukcja]`; przełącznik języka to seria gałęzi
`if (język == n) { atrybut = "tekst" } skok na koniec`, a skoki liczą bajty. Dlatego
każdy blok zachowuje rozmiar i położenie:

- tekst tej samej długości: podmiana 1:1;
- zapas co najmniej 12 bajtów: blok staje się dwoma przypisaniami tego samego
  atrybutu, pierwszym ze spacjami, drugim z właściwym tekstem;
- zapas 1–11 bajtów: dopełnienie znakiem U+001F, który każdy font tego pliku rysuje
  pusty i szeroki na 1 piksel;
- nazwa języka w danych stron (`Русский`): podmiana z dopełnieniem bajtami NUL.

Na koniec przeliczana jest suma końcowa pliku (CRC-32/MPEG-2 po słowach LE z całości
bez ostatnich 4 bajtów, XOR bajtów `0x03`, `0x2E`, `0x3C`). Nagłówki się nie zmieniają.

Po zapisie skrypt sprawdza: identyczny rozmiar, nietknięte nagłówki i ich CRC, zmiany
tylko w podmienianych blokach, zachowane granice wszystkich bloków i cele wszystkich
gałęzi, brak cyrylicy w kodzie (poza 4 bajtami za terminatorem NUL w `0x6E896E`,
których ekran nie wyświetla) i odczyt każdego tekstu z gotowego pliku.

Format odtworzony na podstawie pliku i opisów z
[nixiewright/nxwright](https://github.com/nixiewright/nxwright) (fonty) i
[UNUF/TFTTool](https://github.com/UNUF/TFTTool) (nagłówki, sumy kontrolne); kod tych
projektów nie jest używany.

## Wgranie na drukarkę

Nie w trakcie druku. Nie odłączać zasilania podczas flashowania: przerwany flash
kończy się ekranem „data error”, który da się naprawić tylko ponownym flashem
(upstream #539).

```sh
# na komputerze
scp build/q1_pro_stable_v2.09_pl.tft mks@<drukarka>:/tmp/

# na drukarce
cp /tmp/q1_pro_stable_v2.09_pl.tft ~/FreeDi/screen_firmwares/q1_pro_stable_v2.09.tft
sudo systemctl stop FreeDi.service
cd ~/FreeDi/FreeDiLCD && sudo ~/klippy-env/bin/python3 start.py -debug -force_flash
# po zakończeniu flasha: Ctrl+C
cd ~/FreeDi && git checkout -- screen_firmwares/q1_pro_stable_v2.09.tft
sudo systemctl start FreeDi.service
```

Repozytorium wraca do czystego stanu, a ekran zostaje polski do następnej zmiany
wersji firmware'u ekranu w FreeDi. Potem trzeba powtórzyć patch dla nowego pliku
(skrypt odrzuci nieznany plik — trzeba go wtedy dopisać do `KNOWN_FILES`).

Powrót do oryginału: ta sama procedura bez kopiowania pliku (sam `-force_flash`).

Zmiany nie były jeszcze sprawdzone na sprzęcie. Po pierwszym flashu warto przejść
ekrany: start, wydruk, pauza i anulowanie, ustawienia, wybór języka, wyłączanie, i
zapisać napisy obcięte albo przesunięte.
