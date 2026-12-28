# Cassaforte

Gestore di password per Windows: semplice, cifrato e **solo sul tuo computer** (nessun account, nessun cloud).

## Cosa fa
- Archivio protetto da una **master password**: cifratura AES-256-GCM, chiave derivata con scrypt (N=2^16).
- Voci con nome, utente, password, sito, categoria, note e preferiti; ricerca immediata.
- Generatore di password casuali sicuri e indicatore di robustezza.
- Copia con **svuotamento automatico degli appunti** (30 s di default) ed esclusione dalla cronologia di Windows.
- **Blocco automatico** per inattività e quando riduci la finestra a icona.
- Importa/esporta CSV (formato compatibile con i principali browser), backup dell'archivio, copia di sicurezza automatica.
- **Trasferisci tra dispositivi** (dalla 1.9.0, Impostazioni › Dati): apri la stessa schermata sull'altro PC o [telefono](https://github.com/Cesa028/cassaforte-android) nella stessa rete, scegli il dispositivo e conferma lo stesso codice su tutti e due. Chi riceve decide se **aggiungere solo le novità** (tra due password diverse resta la più recente) o **sostituire tutto**.
- Tema chiaro/scuro (segue il sistema), tastiera completa.

## Scorciatoie
`Ctrl+N` nuova voce · `Ctrl+F` cerca · `Ctrl+E` modifica · `Canc` elimina (con *Annulla*) · `Ctrl+B` copia utente ·
`Ctrl+Maiusc+C` copia password · `Ctrl+G` generatore · `Ctrl+L` blocca · `Ctrl+,` impostazioni

## Sicurezza (in breve)
- La master password non viene mai salvata, in nessun file. Se la dimentichi puoi riaprire l'archivio con la **chiave di recupero** (mostrata una sola volta alla creazione, da conservare fuori dal PC). Senza né password né chiave i dati **non sono recuperabili**.
- Puoi sbloccare con **Windows Hello** (impronta, volto o PIN) da Impostazioni: la master password resta valida come alternativa.
- Sezione **Carte**: carte di credito, di debito e bancomat con numero, intestatario, scadenza, CVC, PIN e Key6 (solo il numero è obbligatorio). Il numero e i codici restano nascosti finché non premi l'occhio e non finiscono mai nell'esportazione CSV.
- Ogni sito può avere **più account**, ognuno con i suoi **codici di recupero** (si possono segnare come usati).
- Il file `%APPDATA%\Cassaforte\cassaforte.vault` contiene solo dati cifrati e autenticati: ogni modifica viene rilevata.
- Dopo una password errata c'è una breve pausa; l'ultima versione valida viene conservata in `cassaforte.vault.bak`.
- Un file CSV esportato **non è cifrato**: cancellalo appena non ti serve.
- Non protegge da un computer già compromesso (keylogger, malware con accesso alla memoria).

## Sviluppo
```
pip install PySide6 cryptography winrt-runtime winrt-Windows.Security.Credentials winrt-Windows.Storage.Streams winrt-Windows.Foundation winrt-Windows.Foundation.Collections pytest
python Cassaforte.pyw             # avvio
python -m pytest tests            # test della cifratura e del generatore
python tests/ui_check.py shots    # verifica dell'interfaccia + screenshot nei due temi
python tests/transfer_ui_check.py shots    # verifica del trasferimento con un secondo dispositivo simulato
python build.py                   # installer (serve Inno Setup 6)
```

© 2026 Cesa028 — Licenza MIT. Componenti di terze parti: vedi `licenses/THIRD-PARTY-NOTICES.txt`.
- **Aggiornamenti**: all'avvio compare una notifica se è uscita una nuova versione (si disattiva in Impostazioni). In Informazioni, «Cerca aggiornamenti» controlla le release di GitHub e, se ce n'è una nuova, la scarica, la verifica e si aggiorna da sola senza passare dal sito. L'archivio non viene toccato.
- **Icone dei siti**: per le voci con un sito, al posto dell'iniziale compare l'icona del sito. Si scaricano dal sito stesso e restano cifrate nell'archivio (si disattivano in Impostazioni).

## Liquid Glass e sicurezza (v1.8.0)
Su Windows 11 con gli effetti di trasparenza attivi la finestra usa lo sfondo acrilico (sfocatura di ciò che sta dietro) e schede traslucide con bordo di luce, in tema chiaro e scuro; altrimenti restano le superfici opache. Include una revisione di sicurezza completa: vedi [SECURITY.md](SECURITY.md). Cambiando la master password vengono rinnovate anche la chiave di recupero (da salvare di nuovo) e la passkey.
