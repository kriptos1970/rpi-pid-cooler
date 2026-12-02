<div align="center">

<img src="rpi_fan_pid/logo.png" alt="RPi Fan PID" width="128">

# RPi Fan PID

**Un add-on Supervisor per Home Assistant che mantiene una ventola PWM a 4 fili sotto controllo PID su Raspberry Pi — anche mentre Home Assistant Core si riavvia.**

[![Apri Home Assistant e aggiungi il repository RPi Fan PID](https://my.home-assistant.io/badges/supervisor_add_addon_repository.svg)](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2Fkriptos1970%2Frpi-pid-cooler)

[![CI](https://github.com/kriptos1970/rpi-pid-cooler/actions/workflows/ci.yml/badge.svg)](https://github.com/kriptos1970/rpi-pid-cooler/actions/workflows/ci.yml)
[![Licenza: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Architetture](https://img.shields.io/badge/arch-aarch64%20%7C%20armv7-lightgrey)

[English](README.md)

</div>

> **Progetto vibe coding.** Questo repository è stato realizzato con un flusso
> di sviluppo conversazionale assistito dall'AI (vibe coding). Implementazione,
> test, documentazione e struttura del repository sono stati prodotti dialogando
> con un assistente AI e revisionati, testati e validati dal maintainer. Vedi
> [Origine e crediti](#origine-e-crediti).

## Cosa fa

RPi Fan PID legge la temperatura della CPU del Raspberry Pi, esegue un PID di
raffreddamento e pilota una ventola a 4 fili su un pin GPIO con PWM. Pubblica
tre sensori di sola lettura in Home Assistant tramite MQTT discovery.

L'add-on esegue il proprio `pigpiod` e il ciclo di controllo dentro il
container, quindi la ventola continua a essere regolata quando Home Assistant
Core si riavvia, si aggiorna o non è temporaneamente disponibile. In quel
momento diventano non disponibili solo i sensori MQTT.

Non c'è un'integrazione HACS, non serve un add-on `pigpio` separato e nessuna
porta `pigpio` viene esposta sulla LAN. Il controller Python si collega a
`pigpiod` su `127.0.0.1:8888` dentro il container dell'add-on.

## Come funziona

```
Home Assistant
├── MQTT discovery ───────────────► 3 sensori di sola lettura
└── Supervisor ───────────────────► opzioni + credenziali MQTT

Add-on RPi Fan PID
├── controller (Python) ──────────► temperatura CPU + PID + fail-safe
├── backend PWM
│   ├── sysfs   /sys/class/pwm/pwmchip0   (25 kHz, se disponibile)
│   └── PWM software tramite pigpiod      (fallback a 20 kHz)
└── pigpiod ──────────────────────► uscita PWM sul GPIO
```

### Ciclo di controllo

1. Legge la temperatura della CPU da
   `/sys/class/thermal/thermal_zone0/temp`. Se il file non è disponibile, il
   controller interroga l'API del Supervisor per
   `sensor.processor_temperature`.
2. Calcola un'uscita di raffreddamento con un PID. L'errore è
   `temperatura - setpoint`, quindi il duty aumenta quando la CPU è più calda
   del target. L'uscita viene limitata a `output_min..output_max`.
3. Applica il duty tramite il backend PWM attivo e lo rilegge.
4. Pubblica velocità ventola, temperatura CPU e stato via MQTT, poi attende
   `sample_time` secondi.

All'avvio il controller collega il backend PWM, applica `startup_output`,
inizializza il termine integrale con quel duty (trasferimento senza salti) e
pubblica lo stato `starting`. Il valore di avvio è un boost voluto: alcune
ventole a 4 fili, compresa la Noctua NF-A4x10 5V PWM usata per i test, non
partono con un duty basso.

### Backend PWM

`pwm_mode: auto` (predefinito) prova il PWM del kernel esposto in
`/sys/class/pwm/pwmchip0`, canale 0, alla frequenza `pwm_frequency` (25 kHz per
impostazione predefinita). Se il chip manca, è in sola lettura o non può essere
configurato, registra il motivo e passa al PWM software di pigpio, limitato a
20 kHz.

| `pwm_mode` | Comportamento |
|---|---|
| `auto` | Prova sysfs a 25 kHz, poi ripiega sul PWM software pigpio fino a 20 kHz |
| `sysfs` | Usa solo `/sys/class/pwm`; genera un errore se non è disponibile |
| `hardware` | Usa il PWM hardware di pigpio; valido su GPIO 12, 13, 18 o 19 |
| `software` | Usa il PWM software di pigpio; la frequenza richiesta è limitata a 20 kHz |

Il fallback software richiede `pigpiod_options: "-s 2"` (il valore
predefinito) per mantenere 20 kHz con un carico CPU più basso. Un'installazione
HAOS standard senza l'overlay PWM del kernel finisce normalmente sul fallback
software; è il comportamento atteso.

### Fail-safe e ripristino

- **Temperatura persa:** la ventola mantiene l'ultimo duty mentre lo stato è
  `sensor_lost`. Dopo `sensor_timeout` secondi senza una temperatura valida il
  controller applica `fail_safe_output` (100 % per impostazione predefinita).
  Quando la temperatura torna, il PID riparte dal duty corrente. Finché manca,
  l'entità della temperatura riporta `unknown`.
- **Errore PWM:** lo stato diventa `pwm_error`, l'handle PWM viene chiuso e il
  controller riprova ogni 2 secondi. Alla riconnessione applica
  `fail_safe_output` e poi riprende il controllo PID.
- **Errore MQTT:** MQTT gira in un loop in background e non ferma il PID. Le
  riconnessioni sono limitate a 10 secondi. I messaggi di discovery, stato e
  disponibilità sono retained.
- **Riavvio di Home Assistant Core:** l'add-on non viene riavviato; la ventola
  continua a essere controllata e le entità MQTT tornano disponibili quando il
  broker è raggiungibile.
- **Arresto/riavvio dell'add-on:** fermare l'add-on ferma `pigpiod`, quindi
  l'uscita PWM può spegnersi. Il controller chiude solo il proprio handle PWM
  allo spegnimento.

### Topic MQTT

| Scopo | Topic |
|---|---|
| Disponibilità | `rpi_fan_pid/availability` (`online` / `offline`) |
| Velocità ventola | `rpi_fan_pid/fan_speed` |
| Temperatura CPU | `rpi_fan_pid/cpu_temperature` |
| Stato | `rpi_fan_pid/status` |
| Prefisso discovery | `homeassistant` |

Le credenziali del broker MQTT sono fornite dal Supervisor tramite il servizio
`mqtt:need` e non vengono mai salvate nelle opzioni dell'add-on né in questo
repository.

## Requisiti

### Hardware

- Raspberry Pi con header a 40 pin (testato su Raspberry Pi 4 con HAOS a 64
  bit).
- Una **ventola PWM a 4 fili da 5 V**; il modello testato è la **Noctua
  NF-A4x10 5V PWM** (40 × 40 × 10 mm, 5000 rpm).
- Un'alimentazione stabile a 5 V per la ventola, con massa in comune con il
  Raspberry Pi.
- Il filo PWM collegato a **GPIO 18** (BCM), pin fisico 12.

| Filo ventola | Raspberry Pi |
|---|---|
| Nero (GND) | GND, pin fisico 6 |
| Giallo (+5 V) | 5 V, pin fisico 2 o 4 |
| Blu (PWM) | GPIO 18, pin fisico 12 |
| Verde (tach) | Non collegato |

Note:

- **Non** alimentare la ventola da un GPIO.
- L'ingresso PWM della Noctua accetta il livello logico 3,3 V del Raspberry Pi;
  non serve un level shifter per il filo PWM.
- L'uscita tach è un segnale open collector a 5 V. Se in futuro viene
  collegata, usare un level shifter o un partitore.
- `output_min: 20` mantiene la ventola sopra la velocità di stallo. Se il
  vostro esemplare si ferma al 20 %, alzatelo a 25–30.
- GPIO 18 è il canale PWM 0. Se un altro servizio usa PWM0, spostate la ventola
  su un altro pin con PWM hardware (12/13/19) oppure usate
  `pwm_mode: software`.

### Software

- Home Assistant OS o Home Assistant Supervised con add-on store.
- Un broker MQTT (per esempio l'add-on Mosquitto) e l'integrazione MQTT di
  Home Assistant.
- Il Supervisor deve poter compilare l'add-on per `aarch64` o `armv7`. La prima
  compilazione compila `pigpio` e può richiedere alcuni minuti.

L'add-on richiede i permessi necessari per pilotare il pin e leggere la
temperatura: `gpio`, `SYS_RAWIO`, `/dev/mem`, `/dev/vcio`, il servizio
`mqtt:need` e `homeassistant_api`.

## Installazione

1. In Home Assistant aprite **Impostazioni → Add-on → Add-on Store**.
2. Menu **⋮** → **Repository** e aggiungete:
   `https://github.com/kriptos1970/rpi-pid-cooler`
   (oppure usate il badge in alto).
3. Aggiornate lo store, aprite **RPi Fan PID** e installatelo.
4. Aprite **Configurazione**, controllate le opzioni e avviate l'add-on.
5. Verificate che Home Assistant abbia creato i tre sensori MQTT.

Per lo sviluppo locale, copiate la cartella `rpi_fan_pid/` nella directory
`/addons` di Home Assistant e installatela da **Add-on locali**.

## Configurazione

| Opzione | Predefinito | Descrizione |
|---|---:|---|
| `setpoint` | 48 | Temperatura CPU target in °C |
| `kp` | 1.3 | Guadagno proporzionale |
| `ki` | 0.1 | Guadagno integrale |
| `kd` | 0.6 | Guadagno derivativo |
| `sample_time` | 10 | Periodo del PID in secondi |
| `output_min` | 20 | Duty minimo della ventola in funzione (%) |
| `output_max` | 100 | Duty massimo della ventola (%) |
| `startup_output` | 60 | Duty applicato all'avvio e usato per inizializzare l'integrale |
| `fail_safe_output` | 100 | Duty usato quando la temperatura CPU viene persa |
| `sensor_timeout` | 30 | Secondi senza temperatura valida prima del fail-safe |
| `pwm_pin` | 18 | Numero GPIO BCM |
| `pwm_mode` | `auto` | `auto`, `sysfs`, `hardware` o `software` |
| `pwm_frequency` | 25000 | Frequenza PWM in Hz; il PWM software è limitato a 20000 |
| `log_level` | `info` | `debug`, `info`, `warning` o `error` |
| `pigpiod_options` | `-s 2` | Argomenti extra per `pigpiod`; `-s 2` dà PWM software a 20 kHz con CPU più bassa |

Cambiare le opzioni riavvia l'add-on. La ventola usa brevemente
`startup_output` e poi riprende il controllo PID.

## Entità Home Assistant

MQTT discovery crea un dispositivo, **RPi Fan PID**, con tre sensori di sola
lettura:

| Entità | Unità | Significato |
|---|---|---|
| `sensor.rpi_fan_pid_fan_speed` | % | Duty PWM effettivo riletto dal backend attivo |
| `sensor.rpi_fan_pid_cpu_temperature` | °C | Temperatura CPU usata dal PID |
| `sensor.rpi_fan_pid_status` | enum | `starting`, `running`, `idle`, `sensor_lost`, `pwm_error` |

`sensor.rpi_fan_pid_fan_speed` è il duty PWM comandato/riletto, non un RPM
misurato: il filo tach non viene usato. Una lettura al 100 % non dimostra che
la ventola stia girando.

Il setpoint e i guadagni del PID non sono volutamente entità di Home Assistant;
si trovano nella configurazione dell'add-on, così la superficie esposta in Home
Assistant resta di sola lettura.

## Test e sviluppo

I test unitari usano oggetti finti per pigpio, MQTT e sysfs. Non richiedono un
Raspberry Pi, `pigpiod`, una ventola o un broker.

```bash
python3 -m venv .venv
.venv/bin/pip install -r rpi_fan_pid/requirements.txt pytest pyyaml ruff
.venv/bin/pytest -q rpi_fan_pid/tests
.venv/bin/ruff check rpi_fan_pid
```

Al momento della scrittura la suite contiene **63 test** e passa con `ruff`.
I test coprono:

- validazione della configurazione e coerenza con `config.yaml`;
- segno del PID, limiti dell'uscita, inizializzazione all'avvio e reset senza
  salti;
- lettura della temperatura e fallback tramite Supervisor;
- selezione e pulizia dei backend PWM pigpio, sysfs e automatico;
- ciclo di controllo, perdita del sensore/fail-safe e comportamento di
  riconnessione;
- payload MQTT di discovery e stato retained;
- attesa di `pigpiod` all'avvio e punto di ingresso del processo.

La CI esegue gli stessi comandi a ogni push e pull request
(`.github/workflows/ci.yml`).

Il comportamento hardware non può essere verificato in CI. I controlli sul
dispositivo sono:

1. L'add-on parte e il log mostra `pigpiod` e il controller.
2. Home Assistant ha le tre entità `sensor.rpi_fan_pid_*`.
3. La ventola parte e continua a girare con `startup_output` e PID normale.
4. La ventola raggiunge la velocità attesa al 20 %, 60 % e 100 %.
5. Il backend PWM attivo e la frequenza sono nel log (PWM software a 20 kHz su
   un'installazione standard).
6. Un riavvio di Home Assistant Core non riavvia l'add-on e le entità tornano
   disponibili.
7. Un riavvio del broker non ferma il controllo della ventola.
8. Il percorso fail-safe viene verificato su una perdita reale di temperatura,
   se possibile.

I controlli storici su hardware e pacchetto sono registrati in
[`docs/VERIFICATION.md`](docs/VERIFICATION.md).

## Origine e crediti

L'add-on è stato realizzato partendo da requisiti, valori di taratura e
convenzioni di repository presi da questi progetti:

| Progetto | Cosa è stato usato |
|---|---|
| [kriptos1970/simple_cooler_heater_pid](https://github.com/kriptos1970/simple_cooler_heater_pid) | L'integrazione HACS precedente sostituita da questo add-on: approccio PID di raffreddamento e taratura già usata sul dispositivo (setpoint 48, Kp 1.3, Ki 0.1, Kd 0.6, sample 10 s, uscita 20–100 %, startup 60 %). La disposizione ventola/GPIO deriva dall'installazione precedente con HACS e add-on `pigpio`. |
| [bvweerd/simple_pid_controller](https://github.com/bvweerd/simple_pid_controller) | Progetto a monte dell'integrazione precedente; concetti PID originali e base dell'approccio cooling mode. |
| [kriptos1970/opencode-ha](https://github.com/kriptos1970/opencode-ha) e [kriptos1970/verdant-ha](https://github.com/kriptos1970/verdant-ha) | Convenzioni del repository: README bilingue, licenza MIT, CI, Dependabot, template issue e pull request, struttura della documentazione. |
| [joan2937/pigpio](https://github.com/joan2937/pigpio) | Demone pigpio e backend PWM usati dall'add-on. |
| [simple-pid](https://pypi.org/project/simple-pid/) | Implementazione PID usata dal controller. |
| [paho-mqtt](https://pypi.org/project/paho-mqtt/) | Client MQTT usato per discovery e pubblicazione dello stato. |
| [Documentazione add-on di Home Assistant](https://developers.home-assistant.io/docs/add-ons/) | Struttura dell'add-on, `config.yaml`/`build.yaml`, servizi s6, servizio MQTT del Supervisor e accesso API. |

Il logo è stato fornito dal maintainer. Non sono stati inclusi screenshot,
opzioni o credenziali dell'installazione Home Assistant reale.

**Vibe coding:** il progetto è stato sviluppato con iterazione conversazionale
assistita dall'AI. Il maintainer ha definito i requisiti, fornito il contesto
hardware e revisionato il risultato; l'assistente AI ha prodotto implementazione,
test, documentazione e struttura del repository. Il comportamento hardware va
comunque verificato sul Raspberry Pi come descritto sopra.

## Sicurezza

Questo add-on pilota una ventola fisica e accede a `/dev/mem` tramite
`pigpiod`. Controllate il cablaggio e l'alimentazione a 5 V prima di avviarlo.
Il fail-safe porta la ventola al 100 % quando la temperatura non è disponibile:
è la direzione sicura per un raffreddatore della CPU, ma può essere rumoroso.

Un solo processo deve pilotare il pin PWM. Non eseguite contemporaneamente la
vecchia integrazione HACS `simple_cooler_heater_pid` o un'altra istanza di
`pigpiod` insieme a questo add-on.

## Licenza

[MIT](LICENSE) © 2026 Maurizio Antonio Sicoli.

Il logo è un asset del progetto. L'add-on usa
[`pigpio`](https://abyz.me.uk/rpi/pigpio/), `simple-pid` e `paho-mqtt`; le
rispettive licenze restano dei rispettivi autori.
