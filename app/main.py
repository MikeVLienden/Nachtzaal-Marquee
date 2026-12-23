import argparse, json, os, re, sys, threading, uuid, queue, urllib.error, time
from pathlib import Path
from PySide6.QtCore import QCoreApplication, QObject, Signal, Slot, QUrl, QTimer, QProcess, Qt, Property, QEvent
from PySide6.QtGui import QGuiApplication
from PySide6.QtQml import QQmlApplicationEngine
from .core import Client, Relay, account_session, config_path, save_session, load_session, rows, quoteid, TICKS
from .subtitle_choice import plex_text_sidecar, selection as subtitle_selection
from .person_credits import library_credits, public_profile
from .launch import resolve, focus_command
from .input import Pads
from .catalog import Catalog, merge, filtered, jf_rows, top_audience, purge_caches, ranking_rating, latest_titles
from .version import APP_VERSION
from .browsemodel import CatalogueRows
from .plex import Plex, safe
from .pairing import quick, plex_pin, PLEX_CONNECTION_ERRORS
from .i18n import UserMessage, error_message, message
from . import beta_log, playback_ui, profile_backup, releases
from .pointer import TVPointer
from .power import FilmOSPower
from .display_idle import DisplayIdle
from .refresh_player import PlayerCadence
from .refresh_rate import stream_rate
from .remote import Receiver
from .subtitles import Track, parse
from .quality import resolve as resolve_quality
from .network_files import NetworkCatalogue, FileRelay, NETWORK, PREFIX, provider_for, config_for
from .season_details import present_season, read_season
from .quality_preview import LatestPreview, read_preview
from .episode_order import next_episode, season_episodes
from .intro_segments import intro_segments
from .sdr_video_output import PlanarOutput, prefers_planar_sdr
from .smb_transport import list_shares, share_config, smb_config, BAD as BAD_SMB_ADDRESS
from .diagnostics import failure_category, log_failure


def discover_smb_servers(cancelled):
    from .smb_discovery import discover_smb_servers as discover

    return discover(cancelled=cancelled)


def merge_catalogues(catalogs, field, prefer):
    return merge([item for cat in catalogs for item in cat.snap.get(field, [])], prefer)


class Backend(QObject):
    smbSharesReady = Signal(int, 'QVariantList', str)
    smbServersReady = Signal(int, 'QVariantList', str)
    _share_active = None
    _share_pending = None
    homeRequested = Signal()
    searchRequested = Signal(str)
    pairCode = Signal(str, str)
    plexChoices = Signal('QVariantList')
    homeLoaded = Signal('QVariantList')
    changed = Signal()
    content = Signal(str, 'QVariantList', str, bool)
    failed = Signal(str, str)
    signedIn = Signal()
    restored = Signal(str)
    playReady = Signal(str, str, int)
    childStarted = Signal(str)
    powerMessage = Signal(str)
    powerAccepted = Signal()
    displayWarning = Signal(str)
    catalogueReady = Signal(str, QObject)
    seasonDetailsReady = Signal(str, 'QVariantMap')
    previewReady = Signal(str, 'QVariantMap')
    nextEpisodeReady = Signal(int, 'QVariantMap')
    personReady = Signal(str, 'QVariantMap')
    watchStatusReady = Signal(str, 'QVariantMap', str)
    watchHomeRefreshed = Signal()
    episodeShelfReady = Signal(int, 'QVariantList')
    introSegmentsReady = Signal(str, 'QVariantList')
    embeddedCaption = Signal(str)
    maintenanceDone = Signal(str, 'QVariantList', str)
    done = Signal(object)

    def __init__(self, allow_display=False):
        super().__init__()
        self.done.connect(lambda f: f(), Qt.QueuedConnection)
        self.cfg = config_path()
        self.note = ''
        self.maintenanceBusy = False
        self.releaseChoices = []
        try:
            self.session = account_session(load_session(self.cfg), 'jellyfin')
        except (ValueError, OSError):
            self.session = {}
            self.note = 'De sessie kon niet veilig worden geopend. Log opnieuw in.'
        self.libraryModels = {section: CatalogueRows(self.decorate, self) for section in ('films', 'series')}
        self.imagePower = FilmOSPower(self)
        self.imagePower.accepted.connect(self.powerAccepted)
        self.imagePower.message.connect(lambda source: self.powerMessage.emit(self.message(source)))
        self.plexDiagnostic = 'idle'
        self.plexPairActive = False
        self.failed.connect(self._record_diagnostic)
        self.displayIdle = DisplayIdle()
        self.seasonRequests = LatestPreview()
        self.seasonRequest = None
        self.previews = LatestPreview()
        self.cadence = PlayerCadence(self, allow_display, self._unstable_hdmi)
        self.sourceCadence = ('', 0)
        self.native_dolby_vision = False
        self.pendingLaunch = None
        self.sdrOutput = PlanarOutput(self)
        self.sdrSource = ('', False)
        self.sdrOutput.caption.connect(self.embeddedCaption)
        self.prefs = {}
        self.preferencesReadable = False
        self.trackInfo = {}
        self.selectedQuality = ''
        self.focusLock = threading.Lock()
        self.mediaScreenActive = False
        self.playReq = 0
        self._network_playback = None
        self.receiver = Receiver(self)
        self.receiver.requested.connect(self.remote_home)
        self.receiver.searchRequested.connect(self.remote_search)
        self.receiver.register()
        self.pair_id = 0
        self.servers = []
        self.catalogs = {}
        self.relays = {}
        self.plexSession = {}
        self.client = None
        self.relay = None
        self.req = 0
        self.epoch = 0
        self.externalTracks = []
        self.sub = Track([])
        self.subid = 0
        self.proc = None
        self.ext = ''
        self.playing = None
        self.sort = 0
        self.sortDescending = None
        self.seen = 0
        self.genre = ''
        self.device = self.session.get('device') or str(uuid.uuid4())
        self.pads = None
        self.jellyfinLogoutPending = False
        self.browseEpoch = self.epoch
        self.changed.connect(self._clear_private_catalogue)
        notes = []
        try:
            self.prefs = load_session(self.cfg.parent / 'preferences.json')
            self.preferencesReadable = True
        except (ValueError, OSError):
            notes.append(
                self.message('Je instellingen konden niet veilig worden geladen. Het bestand is niet gewijzigd.')
            )
        if self.note:
            notes.insert(0, self.message(self.note))
        if self.session.get('token') and self.session.get('uid') and self.session.get('server'):
            self.connect_client(Client(self.session['server'], self.session['uid'], self.session['token'], self.device))
        try:
            session = account_session(load_session(self.cfg.parent / 'plex.json'), 'plex')
            if session.get('token'):
                self.connect_plex(Plex(session.get('server') or '', 'plex', session['token'], self.device))
                self.plexSession = session
        except (ValueError, OSError):
            notes.append(self.message('De Plex-koppeling kon niet veilig worden geopend. Koppel Plex opnieuw.'))
        for provider in sorted(NETWORK):
            data = self.prefs.get(provider)
            if data:
                try:
                    self._connectNetwork(
                        NetworkCatalogue(provider, data, self.cfg.parent, metadata=self._metadataConfig())
                    )
                except (ValueError, OSError, UserMessage) as error:
                    log_failure('login', error, provider=provider)
                    notes.append(self.message('De netwerkmap kon niet veilig worden geopend. Koppel opnieuw.'))
        self.note = ' '.join(notes)
        self.refreshing = False
        self.reports = queue.Queue()
        threading.Thread(target=self.report_loop, daemon=True).start()

    @Property(bool, constant=True)
    def maintenanceAvailable(self):
        return os.environ.get('NACHTZAAL_UI_RESTART') == '1'

    @Property(str, constant=True)
    def backupPartitionName(self):
        return profile_backup.partition_name()

    @Slot(str, str)
    def maintenanceRun(self, action, argument):
        if (
            not self.maintenanceAvailable
            or self.maintenanceBusy
            or action not in ('backup', 'restore', 'versions', 'install')
        ):
            return
        if self.playing or self.pendingLaunch or self.activeExternal:
            self.maintenanceDone.emit(action, [], self.message('Stop eerst met afspelen.'))
            return
        self.maintenanceBusy = True
        repo = releases.configured_repo() if action in ('versions', 'install') else ''
        profile = self.cfg.parent
        choices = {row['tag'] for row in self.releaseChoices}

        def finish(result=None, error='', legacy=False):
            if legacy:
                self.maintenanceBusy = False
                self.maintenanceDone.emit(action, [{'legacyPasswordRequired': True}], '')
                return
            if not error and action == 'restore':
                try:
                    profile_backup.restore(profile, result)
                except (ValueError, OSError, UserMessage) as exc:
                    log_failure('restore', exc)
                    error = self.message('De configuratie kon niet worden teruggezet.')
            self.maintenanceBusy = False
            if action == 'versions':
                self.releaseChoices = result if not error else []
            if not error and action == 'backup':
                error = self.message(
                    'Back-up opgeslagen op %1. Kopieer het bestand naar je pc.', self.backupPartitionName
                )
            self.maintenanceDone.emit(action, self.releaseChoices if action == 'versions' else [], error)
            if not error and action in ('restore', 'install'):
                QCoreApplication.exit(75)

        def work():
            try:
                result = None
                if action == 'backup':
                    profile_backup.export(profile)
                elif action == 'restore':
                    result = profile_backup.read(argument)
                elif not repo:
                    raise UserMessage('Voor deze image is nog geen GitHub-updaterepo ingesteld.')
                elif action == 'versions':
                    result = releases.versions(repo)
                elif argument not in choices:
                    raise UserMessage('Kies eerst een versie uit de GitHub-lijst.')
                else:
                    releases.stage(repo, argument)
                self.done.emit(lambda: finish(result))
            except profile_backup.LegacyPasswordRequired:
                self.done.emit(lambda: finish(legacy=True))
            except UserMessage as exc:
                source, values = exc.source, exc.values
                self.done.emit(lambda: finish(error=self.message(source, *values)))
            except Exception as exc:
                log_failure(action, exc)
                source = {
                    'backup': 'De back-up kon niet worden opgeslagen.',
                    'restore': 'De back-up kon niet worden gelezen.',
                    'versions': 'De GitHub-versies konden niet worden opgehaald.',
                    'install': 'Deze update kon niet veilig worden geïnstalleerd.',
                }[action]
                self.done.emit(lambda: finish(error=self.message(source)))

        threading.Thread(target=work, daemon=True).start()

    def message(self, source, *values):
        return message(self.interfaceLanguage, source, *values)

    def errorMessage(self, error, fallback):
        return error_message(self.interfaceLanguage, error, fallback)

    def _record_diagnostic(self, tag, msg):
        if tag == 'play':
            self._releaseNetworkPlayback()
        if tag == 'plexChoice':
            # Match canonical provider outcomes, not fragments of Dutch text.
            outcomes = {
                **PLEX_CONNECTION_ERRORS,
                'timeout': 'Plex reageert te langzaam. Probeer opnieuw of controleer de verbinding met je server.',
                'storage': 'De Plex-koppeling kan niet worden opgeslagen. Controleer de opslag van Nachtzaal.',
            }
            self.plexDiagnostic = next(
                (key for key, source in outcomes.items() if msg in (source, self.message(source))), 'network'
            )
        elif tag == 'pair' and self.plexPairActive:
            self.plexDiagnostic = 'account'

    @Slot(result='QVariantMap')
    def diagnostics(self):
        connectors = []
        dvtest = {}
        if getattr(self, 'standalone_image', False):
            from .hdmi_probe import dv_test_result

            dvtest = dv_test_result()
            for entry in sorted(Path('/sys/class/drm').glob('card*-HDMI-A-*'))[:16]:
                if not re.fullmatch(r'card[0-9]+-HDMI-A-[0-9]+', entry.name):
                    continue
                try:
                    if (entry / 'status').read_text().strip() == 'connected':
                        connectors.append(entry.name.split('-', 1)[1])
                except OSError:
                    continue
        return {
            'plex': self.plexDiagnostic,
            'power': self.imagePower.last_result,
            'broker': self.imagePower.broker_status(),
            'connected': self.hasPlex,
            'image': getattr(self, 'standalone_image', False),
            'hdmi': ', '.join(connectors),
            'dvtest': dvtest,
        }

    @Slot(result='QVariantList')
    def hdmiCapabilities(self):
        if not getattr(self, 'standalone_image', False):
            return []
        from .hdmi_probe import inventory

        return inventory()

    def _clear_private_catalogue(self):
        if self.browseEpoch != self.epoch:
            self.browseEpoch = self.epoch
            for model in self.libraryModels.values():
                model.replace([])

    @Property(bool, constant=True)
    def canPowerOffImage(self):
        return self.imagePower.available()

    @Slot()
    def requestPowerOff(self):
        self._requestPower('poweroff')

    @Slot()
    def requestReboot(self):
        self._requestPower('reboot')

    def _requestPower(self, action):
        if self.mediaScreenActive or self.proc or self.pendingLaunch:
            self.powerMessage.emit(self.message('Sluit eerst de speler.'))
            return
        self.imagePower.request(action)

    def nudgeFocus(self):
        # Compositor activation requires host opt-in. Never pass user/media/query data to the helper.
        # This is deliberately separate from the external client's process and returnCommands.
        import subprocess

        if not self.focusLock.acquire(blocking=False):
            return

        def run():
            try:
                cmd = focus_command(self.cfg.parent / 'apps.json')
                if cmd:
                    subprocess.run(
                        cmd,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        timeout=5,
                        check=True,
                    )
            except (TypeError, ValueError, OSError, subprocess.SubprocessError):
                self.failed.emit('focus', self.message('Controleer de lokale focushelper en de rechten van apps.json.'))
            finally:
                self.focusLock.release()

        threading.Thread(target=run, daemon=True).start()

    def remote_home(self):
        if self.pads and self.proc:
            self.pads.active = True
        self.homeRequested.emit()
        self.nudgeFocus()

    @Slot()
    def releaseReturnFocus(self):
        if self.pads and self.proc:
            self.pads.active = False

    def remote_search(self, query):
        self._releaseNetworkPlayback()
        self.playReq += 1
        self.searchRequested.emit(query)
        self.nudgeFocus()

    @Slot(result=bool)
    def pointerCanPreview(self):
        # TVPointer sees the actual window input before QML sees hover events from its layout.
        return QGuiApplication.instance().property('marqueeMouseActive') is not False

    @Slot(bool)
    def mediaScreen(self, active):
        self.mediaScreenActive = active
        if not active:
            self.cadence.left()
            # A title that failed or was cancelled before its first frame never
            # reports /Stopped, but must not keep counting as active playback.
            if self.playing:
                self._endPlayback()

    def _releaseNetworkPlayback(self):
        if self._network_playback is not None:
            self._network_playback.playback_active.clear()
            self._network_playback = None

    def _endPlayback(self):
        self._releaseNetworkPlayback()
        beta_log.emit('playback.state', state='stopped')
        self.playing = None
        self.subid += 1
        self.externalTracks = []
        self.trackInfo = {}
        self.sub = Track([])
        self.selectedQuality = ''
        self.changed.emit()

    @Slot(str, QObject, QObject, result=QObject)
    def playbackVideoOutput(self, url, direct, display):
        # No video bridge on sidecar-only titles or during teardown. Unknown
        # server metadata must not let late-discovered in-band cues bypass us.
        embedded = bool(self.trackInfo.get('subtitle')) or not any(self.trackInfo.values())
        return self.sdrOutput.route(
            bool(url) and self.sdrSource == (url, True), display, direct, overlay=bool(url) and embedded
        )

    @Slot(str, result=bool)
    def expectVideo(self, url):
        if not self.matchRefresh or self.ext:
            return False
        return self.cadence.expect(url, self.sourceCadence[1] if self.sourceCadence[0] == url else 0)

    @Slot(QObject, result=int)
    def videoStartState(self, player):
        if not self.mediaScreenActive or not self.matchRefresh or self.ext:
            return 0
        return self.cadence.gate(player)

    @Slot()
    def episodeTransition(self):
        self.cadence.transition()

    @Slot()
    def cancelPendingPlay(self):
        self._releaseNetworkPlayback()
        self.playReq += 1
        self.cadence.release()

    @Property(bool, notify=changed)
    def matchRefresh(self):
        return self.prefs.get('matchRefresh', True) is not False

    def _unstable_hdmi(self):
        # Record the observed HDMI fault, but never silently override the
        # user's automatic/fixed choice or queue another modeset.
        if self.matchRefresh and not self.mediaScreenActive and not self.ext:
            self.displayWarning.emit(self.message('De HDMI-verbinding viel opnieuw weg na de schermwissel.'))
            print('MarqueeDisplay repeated-link-loss-after-restore', file=sys.stderr, flush=True)

    @Slot(bool)
    def videoPlaying(self, active):
        beta_log.emit('playback.state', state='active' if active else 'inactive')
        self.displayIdle.set_playing(active)

    def report_loop(self):
        while True:
            job = self.reports.get()
            if job is None:
                break
            c, event, data = job
            try:
                if isinstance(c, NetworkCatalogue):
                    c.report(data['ItemId'], event, data['PositionTicks'])
                elif isinstance(c, Plex):
                    c.json(
                        '/:/timeline',
                        {
                            'ratingKey': data['ItemId'],
                            'key': '/library/metadata/' + data['ItemId'],
                            'time': data['PositionTicks'] // 10000,
                            'duration': data.get('Duration', 0),
                            'state': 'stopped'
                            if event == '/Stopped'
                            else ('paused' if data['IsPaused'] else 'playing'),
                        },
                        timeout=5,
                    )
                else:
                    c.json('/Sessions/Playing' + event, data=data, timeout=5)
            except Exception as error:
                log_failure(
                    'progress',
                    error,
                    provider=c.kind
                    if isinstance(c, NetworkCatalogue)
                    else 'plex'
                    if isinstance(c, Plex)
                    else 'jellyfin',
                )

    def _replaceCatalogue(self, provider, client):
        previous = self.catalogs.get(provider)
        if previous is not None:
            # Stop old refreshes before the new catalogue opens the disk cache.
            previous.discard(remove_cache=False)
        catalogue = Catalog(provider, client, self.cfg.parent)
        if previous is not None and previous.path != catalogue.path:
            try:
                previous.discard()
            except OSError as error:
                # Sign-out will retry removal of any stale cache left on disk.
                log_failure('relink-cache', error, provider=provider)
        self.catalogs[provider] = catalogue
        beta_log.emit('account.state', provider=provider, state='linked')

    def connect_client(self, c):
        if self.relay:
            self.relay.close()
        self.client = c
        self.relay = Relay(c)
        self._replaceCatalogue('jellyfin', c)
        self.relays['jellyfin'] = self.relay
        self.epoch += 1
        self.changed.emit()

    def connect_plex(self, c):
        if 'plex' in self.relays:
            self.relays['plex'].close()
        self._replaceCatalogue('plex', c)
        self.relays['plex'] = Relay(c)
        self.epoch += 1
        self.changed.emit()

    @Property(bool, constant=True)
    def networkFilesAvailable(self):
        return True

    @Property(bool, notify=changed)
    def hasSmb(self):
        return 'smb' in self.catalogs

    @Property(bool, notify=changed)
    def hasNfs(self):
        return 'nfs' in self.catalogs

    def _metadataConfig(self):
        value = self.prefs.get('fileMetadata') or {}
        if not isinstance(value, dict):
            return {}
        key = value.get('key')
        return dict(provider='omdb', key=key) if value.get('provider') == 'omdb' and isinstance(key, str) else {}

    @Property(str, notify=changed)
    def smbMetadataProvider(self):
        return self._metadataConfig().get('provider', 'none')

    @Property(bool, notify=changed)
    def smbMetadataKeyConfigured(self):
        return bool(self._metadataConfig().get('key'))

    @Slot(str, str, result=bool)
    def setSmbMetadata(self, provider, key):
        if provider not in ('none', 'omdb'):
            return False
        key = key.strip() or self._metadataConfig().get('key', '')
        if provider == 'omdb' and not re.fullmatch(r'[A-Za-z0-9]{4,64}', key):
            self.failed.emit('preferences', self.message('Vul een geldige OMDb API-sleutel in.'))
            return False
        values = dict(provider=provider, key=key if provider == 'omdb' else '')
        if not self.setPref('fileMetadata', values):
            return False
        cleaned = True
        for kind in NETWORK:
            if kind in self.catalogs:
                try:
                    self.catalogs[kind].set_metadata(values)
                except OSError as error:
                    cleaned = False
                    log_failure('catalogue-refresh', error, provider=kind)
        if not cleaned:
            self.failed.emit(
                'preferences',
                self.message('De metadata-instelling is opgeslagen, maar de oude cache kon niet worden gewist.'),
            )
        return cleaned

    @Slot(str, result='QVariantMap')
    def networkSettings(self, provider):
        if provider not in NETWORK:
            return {}
        cat = self.catalogs.get(provider)
        if cat is None:
            return {}
        # Return only non-secret fields. Explicitly re-enter password on changes.
        return {k: cat.config[k] for k in ('url', 'user', 'protocol') if k in cat.config}

    def _connectNetwork(self, cat, new_relay=None):
        provider = cat.kind
        new_relay = new_relay or FileRelay(cat)
        previous = self.catalogs.get(provider)
        relay = self.relays.get(provider)
        if relay:
            relay.close()
        if previous:
            try:
                previous.discard()
            except OSError as error:
                log_failure('logout-cache', error, provider=provider)
        self.catalogs[provider] = cat
        self.relays[provider] = new_relay
        self.epoch += 1
        self.changed.emit()
        beta_log.emit('account.state', provider=provider, state='linked')

    @Slot()
    def cancelSmbShares(self):
        self._share_pending = None
        if self._share_active is not None:
            self._share_active.set()

    @Slot(str, result=str)
    def smbServerIdentity(self, address):
        # The same pure parser used by enumeration; no credentials or I/O.
        try:
            return share_config(address, '', '', 'auto')['url'][6:-1]
        except (UserMessage, ValueError, UnicodeError):
            return ''

    @Slot(str, result=str)
    def smbShareIdentity(self, address):
        # Discovery returns exactly a canonical authority/single-share path.
        # Reject schemes, userinfo, traversal, extra paths and malformed escapes.
        if len(address) > 4096 or address.count('/') != 1:
            return ''
        try:
            canonical = smb_config('smb://' + address, '', '', 'auto')['url']
            if canonical != 'smb://' + address:
                return ''
            return self.smbServerIdentity(address)
        except (UserMessage, ValueError, UnicodeError):
            return ''

    @Slot(int, str, str, str, str)
    def smbShares(self, ticket, address, user, password, protocol):
        self._startSmbRequest('shares', ticket, (address, user, password, protocol))

    @Slot(int)
    def discoverSmbServers(self, ticket):
        self._startSmbRequest('servers', ticket, ())

    def _startSmbRequest(self, operation, ticket, args):
        # Only the Qt thread changes the active generation and latest pending request.
        self.cancelSmbShares()
        epoch, pair = self.epoch, self.pair_id
        if self._share_active is not None:
            self._share_pending = (operation, ticket, args, epoch, pair)
            return
        self._share_active = cancelled = threading.Event()

        def publish(kind, request_ticket, rows, source):
            signal = self.smbSharesReady if kind == 'shares' else self.smbServersReady
            signal.emit(request_ticket, rows, self.message(source) if source else '')

        def finish(rows, source):
            if self._share_active is not cancelled:
                return
            self._share_active = None
            pending, self._share_pending = self._share_pending, None
            interrupted = 'Er ging iets mis in Marquee. Probeer opnieuw.'
            if pending:
                kind, request_ticket, request_args, request_epoch, request_pair = pending
                if request_pair == self.pair_id:
                    if request_epoch == self.epoch:
                        self._startSmbRequest(kind, request_ticket, request_args)
                    else:
                        # Unrelated account changes need not leave the SMB
                        # form. Close the latest request without stale data.
                        publish(kind, request_ticket, [], interrupted)
            elif not cancelled.is_set() and pair == self.pair_id:
                if epoch == self.epoch:
                    publish(operation, ticket, rows, source)
                else:
                    publish(operation, ticket, [], interrupted)

        def work():
            rows, source = [], ''
            try:
                if operation == 'shares':
                    rows = list_shares(*args, cancelled)
                else:
                    rows = discover_smb_servers(cancelled.is_set)
            except UserMessage as exc:
                if operation == 'shares':
                    source = (
                        exc.source
                        if exc.source in ('Kies SMB2, SMB3 of Automatisch.', 'Ongeldige SMB-inloggegevens.')
                        else BAD_SMB_ADDRESS
                    )
                else:
                    source = 'Er ging iets mis in Marquee. Probeer opnieuw.'
            except PermissionError:
                source = 'Geen toegang voor deze gebruiker.'
            except TimeoutError:
                source = 'De server reageert te langzaam. Probeer opnieuw.'
            except Exception:
                source = (
                    'De server is niet bereikbaar. Controleer het adres en de verbinding.'
                    if operation == 'shares'
                    else 'Er ging iets mis in Marquee. Probeer opnieuw.'
                )
            try:
                self.done.emit(lambda: finish(rows, source))
            except RuntimeError:
                pass  # Qt object already destroyed.

        try:
            threading.Thread(target=work, daemon=True).start()
        except RuntimeError:
            finish([], 'Er ging iets mis in Marquee. Probeer opnieuw.')

    @Slot(str, str, str, str, str)
    def networkLogin(self, provider, url, user, password, protocol):
        if provider not in NETWORK:
            return
        self.cancelPair()
        pid = self.pair_id

        def work():
            config = config_for(provider, dict(url=url, user=user, password=password, protocol=protocol))
            probe = NetworkCatalogue(provider, config, self.cfg.parent)
            try:
                probe.check()
            except PermissionError:
                raise UserMessage('Geen toegang voor deze gebruiker.') from None
            finally:
                # A cancelled/late login result owns no open native NFS context,
                # and no worker-created catalogue can retain obsolete metadata settings.
                try:
                    probe.discard(remove_cache=False)
                except OSError as error:
                    log_failure('login', error, provider=provider)
            return config

        def ok(config):
            cat = NetworkCatalogue(provider, config, self.cfg.parent, metadata=self._metadataConfig())
            try:
                relay = FileRelay(cat)
            except Exception:
                cat.discard(remove_cache=False)
                raise
            if not self.setPref(provider, cat.config, tag='login'):
                relay.close()
                cat.discard(remove_cache=False)
                return
            self._connectNetwork(cat, relay)
            self.signedIn.emit()

        self.async_('login', work, ok, lambda: self.pair_id == pid)

    @Slot(str, result=bool)
    def networkLogout(self, provider):
        if provider not in NETWORK or not self.setPref(provider, {}, tag='logout'):
            return False
        self._detachCatalogue(provider)
        return True

    @Property(str, constant=True)
    def appVersion(self):
        return APP_VERSION

    @Property(bool, notify=changed)
    def hasPlex(self):
        return 'plex' in self.catalogs

    @Property(bool, notify=changed)
    def hasJellyfin(self):
        return 'jellyfin' in self.catalogs

    @Property(str, notify=changed)
    def preferred(self):
        value = self.prefs.get('playbackSource', 'auto')
        return value if value in ('auto', 'plex', 'jellyfin') else 'auto'

    @property
    def cataloguePreference(self):
        choice = self.preferred
        return 'jellyfin' if choice == 'auto' else choice

    @Slot(str)
    def setPreferred(self, value):
        if value in ('auto', 'plex', 'jellyfin') and value != self.preferred:
            self.setPref('playbackSource', value, tag='sourcePreference')

    def setPref(self, key, value, *, tag='preferences'):
        beta_log.emit('ui.preference', setting=key)
        if not self.preferencesReadable:
            self.failed.emit(
                tag, self.message('Je instellingen konden niet worden geladen. Wijzigingen zijn niet opgeslagen.')
            )
            return False
        updated = dict(self.prefs, **{key: value})
        if not self._storeAccountState(
            self.cfg.parent / 'preferences.json',
            updated,
            tag,
            'Instellingen konden niet worden opgeslagen. Controleer de opslag van Nachtzaal.',
        ):
            return False
        self.prefs = updated
        self.changed.emit()
        return True

    def _storeAccountState(self, path, data, tag, error):
        try:
            if data is None:
                path.unlink(missing_ok=True)
            else:
                save_session(path, data)
        except OSError:
            self.failed.emit(tag, self.message(error))
            return False
        return True

    @Property(str, notify=changed)
    def interfaceLanguage(self):
        return 'nl' if self.prefs.get('interfaceLanguage') == 'nl' else 'en'

    @Slot(str)
    def setInterfaceLanguage(self, lang):
        if lang in ('nl', 'en') and lang != self.interfaceLanguage:
            self.setPref('interfaceLanguage', lang, tag='language')

    @Property(int, notify=changed)
    def seekStep(self):
        return self.prefs.get('seekStep', 10) if self.prefs.get('seekStep') in (5, 10, 30, 60) else 10

    @Property(str, notify=changed)
    def subtitlePolicy(self):
        return self.prefs['subtitle'] if self.prefs.get('subtitle') in ('english', 'off', 'manual') else 'english'

    @Property(bool, notify=changed)
    def hadesSubtitlesEnabled(self):
        return self.prefs.get('hadesSubtitlesEnabled') is True

    @Property(str, notify=changed)
    def hadesSubtitleLanguage(self):
        value = self.prefs.get('hadesSubtitleLanguage')
        return value if value in ('english', 'english_sdh', 'dutch') else 'english'

    @Property(str, notify=changed)
    def hadesSubtitlePolicy(self):
        enabled = self.prefs.get('hadesSubtitlesEnabled')
        if type(enabled) is not bool:
            return 'manual'
        return self.hadesSubtitleLanguage if enabled else 'off'

    @Slot(bool)
    def setHadesSubtitlesEnabled(self, enabled):
        self.setPref('hadesSubtitlesEnabled', bool(enabled))

    @Slot(str)
    def setHadesSubtitleLanguage(self, language):
        if language in ('english', 'english_sdh', 'dutch'):
            self.setPref('hadesSubtitleLanguage', language)

    @Property(bool, notify=changed)
    def resumeTitles(self):
        return self.prefs.get('resume', True) is not False

    @Slot(str)
    def changePreference(self, key):
        if key == 'seekStep':
            steps = (5, 10, 30, 60)
            self.setPref(key, steps[(steps.index(self.seekStep) + 1) % len(steps)])
        elif key == 'subtitle':
            vals = ('manual', 'english', 'off')
            self.setPref(key, vals[(vals.index(self.subtitlePolicy) + 1) % len(vals)])
        elif key == 'resume':
            self.setPref(key, not self.resumeTitles)
        elif key == 'matchRefresh':
            if self.setPref(key, not self.matchRefresh) and not self.matchRefresh:
                self.cadence.disable()

    @Slot(str, int, int, result='QVariantMap')
    def serverTrack(self, kind, index, count):
        tracks = self.trackInfo.get(kind, [])
        return tracks[index] if len(tracks) == count and 0 <= index < count else {}

    @staticmethod
    def sidecarLabel(st, plex=False):
        # Human-readable title alone can be "SDH" or omit the forced flag.
        title = (st.get('displayTitle') or st.get('title') if plex else st.get('DisplayTitle') or st.get('Title')) or ''
        lang = (st.get('languageCode') or st.get('language') if plex else st.get('Language')) or ''
        vals = [str(title)] if title else []
        if lang and str(lang).casefold() not in str(title).casefold().split():
            vals.append(str(lang))
        if (st.get('IsForced') is True or str(st.get('forced', '0')).lower() in ('true', '1')) and 'forced' not in str(
            title
        ).lower():
            vals.append('forced')
        return ' · '.join(vals) or 'Extern'

    @staticmethod
    def trackLabels(streams, plex=False):
        result = {'audio': [], 'subtitle': []}
        for st in streams:
            kind = (
                {'2': 'audio', '3': 'subtitle'}.get(str(st.get('streamType')))
                if plex
                else str(st.get('Type', '')).lower()
            )
            if kind not in result:
                continue
            if (plex and st.get('key')) or st.get('IsExternal'):
                continue
            title = (
                st.get('displayTitle') or st.get('extendedDisplayTitle')
                if plex
                else st.get('DisplayTitle') or st.get('Title')
            ) or ''
            lang = (st.get('language') or st.get('languageCode') if plex else st.get('Language')) or ''
            codec = str((st.get('codec') if plex else st.get('Codec')) or '').upper()
            label = ' · '.join(str(t) for t in (lang, codec) if t)
            if (st.get('IsForced') or str(st.get('forced', '0')) == '1') and 'forced' not in title.lower():
                label += ' · forced'
            if st.get('IsHearingImpaired') or str(st.get('hearingImpaired', '0')) == '1':
                label += ' · SDH'
            result[kind].append({'title': str(title or lang), 'subtitle': label.strip(' ·')})
        return result

    @Slot()
    def cancelPair(self):
        self.cancelSmbShares()
        self.pair_id += 1
        self.servers = []

    @Slot(str)
    def quickConnect(self, url):
        if not self._mayConnectJellyfin():
            return
        self.plexPairActive = False
        self.pair_id += 1
        pid = self.pair_id

        def job():
            c = Client(url, device=self.device)
            ses = quick(c, lambda code: self.pairCode.emit('Jellyfin', code), lambda: self.pair_id == pid)
            return c, ses

        def ok(v):
            c, ses = v
            if not self._storeAccountState(
                self.cfg,
                ses,
                'pair',
                'De Jellyfin-koppeling kan niet worden opgeslagen. Controleer de opslag van Nachtzaal.',
            ):
                return
            self.session = ses
            self.connect_client(c)
            self.signedIn.emit()

        self.async_('pair', job, ok, lambda: self.pair_id == pid)

    @Slot()
    def startPlexPin(self):
        self.plexDiagnostic = 'account-pending'
        self.plexPairActive = True
        self.pair_id += 1
        pid = self.pair_id

        def ok(x):
            self.plexDiagnostic = 'discovered'
            self.servers = x
            self.plexChoices.emit([a[0] for a in x])

        self.async_(
            'pair',
            lambda: plex_pin(self.device, lambda code: self.pairCode.emit('Plex', code), lambda: self.pair_id == pid),
            ok,
            lambda: self.pair_id == pid,
        )

    @Slot(int)
    def choosePlex(self, i):
        if not (0 <= i < len(self.servers)):
            return
        self.pair_id += 1
        pid = self.pair_id
        name, addresses, t = self.servers[i]
        self.plexDiagnostic = 'connecting'
        pending = True

        def expire():
            nonlocal pending
            if pending and self.pair_id == pid:
                pending = False
                self.failed.emit(
                    'plexChoice',
                    self.message(
                        'Plex reageert te langzaam. Probeer opnieuw of controleer de verbinding met je server.'
                    ),
                )

        def job():
            from .pairing import connect_plex_server

            return connect_plex_server(addresses, t, self.device, lambda: pending and self.pair_id == pid)

        def ok(c):
            nonlocal pending
            pending = False
            session = {'token': c.token, 'server': c.base}
            if not self._storeAccountState(
                self.cfg.parent / 'plex.json',
                session,
                'plexChoice',
                'De Plex-koppeling kan niet worden opgeslagen. Controleer de opslag van Nachtzaal.',
            ):
                self.plexDiagnostic = 'storage'
                return
            self.plexDiagnostic = 'connected'
            self.plexSession = session
            self.servers = []
            self.connect_plex(c)
            self.signedIn.emit()

        # The deadline also covers DNS, which may ignore the socket timeout.
        QTimer.singleShot(13500, expire)

        def guarded():
            nonlocal pending
            allowed = pending and self.pair_id == pid
            pending = False
            return allowed

        self.async_('plexChoice', job, ok, guarded)

    @Slot(result=bool)
    def logoutPlex(self):
        if not self._storeAccountState(
            self.cfg.parent / 'plex.json',
            None,
            'logout',
            'De Plex-koppeling kan niet worden verwijderd. Controleer de opslag van Nachtzaal.',
        ):
            return False
        self.plexSession = {}
        self._detachCatalogue('plex')
        return True

    @Slot(str, str)
    def plexLogin(self, url, token):
        self.cancelPair()
        pid = self.pair_id

        def work():
            c = Plex(url, 'plex', token.strip(), self.device)
            c.libraries()
            return c

        def ok(c):
            session = {'token': c.token, 'server': c.base}
            if not self._storeAccountState(
                self.cfg.parent / 'plex.json',
                session,
                'login',
                'De Plex-koppeling kan niet worden opgeslagen. Controleer de opslag van Nachtzaal.',
            ):
                return
            self.plexSession = session
            self.connect_plex(c)
            self.signedIn.emit()

        self.async_('login', work, ok, lambda: self.pair_id == pid)

    @Property(bool, notify=changed)
    def connected(self):
        return bool(self.catalogs)

    @Property(str, notify=changed)
    def displayName(self):
        return self.session.get('name', '')

    @Property(str, notify=changed)
    def server(self):
        return self.session.get('server', '')

    @Property(str, constant=True)
    def startupNote(self):
        return self.note

    def _worker_message(self, kind, status):
        if kind == 'http':
            source = {
                401: 'Inloggen vereist. Controleer je gegevens of meld je opnieuw aan.',
                403: 'Geen toegang voor deze gebruiker.',
                404: 'Niet gevonden op deze server.',
            }.get(status)
            if source:
                return self.message(source)
            if status is not None:
                return self.message('Server antwoordde met HTTP %1.', status)
            return self.message('De server gaf een onleesbaar antwoord. Probeer opnieuw.')
        return self.message(
            {
                'network': 'De server is niet bereikbaar. Controleer het adres en de verbinding.',
                'timeout': 'De server reageert te langzaam. Probeer opnieuw.',
                'dns': 'De naam van de server kan niet worden opgezocht. Controleer de DNS-instellingen.',
                'tls': 'De beveiligde verbinding kon niet worden gecontroleerd. Controleer het servercertificaat.',
                'response': 'De server gaf een onleesbaar antwoord. Probeer opnieuw.',
                'local': 'Een lokaal bestand kon niet worden geopend of opgeslagen.',
                'internal': 'Er ging iets mis in Marquee. Probeer opnieuw.',
            }[kind]
        )

    def async_(self, tag, fn, ok, guard=None):
        epoch = self.epoch

        def active():
            return self.epoch == epoch and (not guard or guard())

        def deliver_result(value):
            if not active():
                return
            try:
                ok(value)
            except Exception as error:
                log_failure(tag, error, category='user' if isinstance(error, UserMessage) else None)
                deliver_outcome(outcome(error))

        def outcome(error):
            if isinstance(error, UserMessage):
                return ('user', error.source, error.values)
            return failure_category(error)

        def run():
            try:
                value = fn()
            except Exception as error:
                log_failure(tag, error, category='user' if isinstance(error, UserMessage) else None)
                # Retain only the structured safe fields needed for UI; the
                # exception and its traceback stay in the worker.
                data = outcome(error)
                self.done.emit(lambda d=data: deliver_outcome(d) if active() else None)
                return
            self.done.emit(lambda: deliver_result(value))

        def deliver_outcome(data):
            if data[0] == 'user':
                self.failed.emit(tag, self.message(data[1], *data[2]))
            else:
                self.failed.emit(tag, self._worker_message(*data))

        threading.Thread(target=run, daemon=True).start()

    @Slot(str, str, str)
    def login(self, server, user, pwd):
        if not self._mayConnectJellyfin():
            return
        self.cancelPair()
        pid = self.pair_id

        def fn():
            c = Client(server, device=self.device)
            s = c.login(user, pwd)
            return c, s

        def ok(pair):
            c, s = pair
            if not self._storeAccountState(
                self.cfg,
                s,
                'login',
                'De Jellyfin-koppeling kan niet worden opgeslagen. Controleer de opslag van Nachtzaal.',
            ):
                return
            self.session = s
            self.connect_client(c)
            self.signedIn.emit()

        self.async_('login', fn, ok, lambda: self.pair_id == pid)

    @Slot(result=bool)
    def logout(self):
        if not self._storeAccountState(
            self.cfg,
            None,
            'logout',
            'De Jellyfin-koppeling kan niet worden verwijderd. Controleer de opslag van Nachtzaal.',
        ):
            return False
        client = self.client
        self.client = self.relay = None
        self.session = {}
        self.jellyfinLogoutPending = bool(client and client.token)
        self._detachCatalogue('jellyfin')
        if self.jellyfinLogoutPending:
            threading.Thread(target=self._endJellyfinSession, args=(client,), daemon=True).start()
        return True

    def _detachCatalogue(self, provider):
        self.epoch += 1
        relay = self.relays.pop(provider, None)
        catalogue = self.catalogs.pop(provider, None)
        if relay:
            relay.close()
        removed = True
        if catalogue:
            try:
                catalogue.discard()
            except OSError as error:
                removed = False
                log_failure('logout-cache', error, provider=provider)
        if relay or catalogue:
            beta_log.emit('account.state', provider=provider, state='unlinked')
        # Also remove caches left behind by earlier sign-ins or older versions.
        try:
            purge_caches(self.cfg.parent, [cat.path for cat in self.catalogs.values()])
        except OSError as error:
            removed = False
            log_failure('logout-cache', error, provider=provider)
        self.changed.emit()
        if not removed:
            # Show the warning after the caller has navigated away from settings.
            QTimer.singleShot(
                0,
                lambda: self.failed.emit(
                    'logout', self.message('Afgemeld, maar de lokale bibliotheekcache kon niet worden gewist.')
                ),
            )

    def _mayConnectJellyfin(self):
        if self.jellyfinLogoutPending:
            self.failed.emit('login', self.message('Jellyfin rondt het afmelden af. Probeer het zo opnieuw.'))
            return False
        return True

    def _endJellyfinSession(self, client):
        confirmed = False
        try:
            client.end_session()
            confirmed = True
        except Exception as error:
            log_failure('logout-session', error, provider='jellyfin')
        self.done.emit(lambda: self._finishJellyfinLogout(confirmed))

    def _finishJellyfinLogout(self, confirmed):
        self.jellyfinLogoutPending = False
        if not confirmed:
            self.failed.emit(
                'logout', self.message('Lokaal afgemeld. Jellyfin kon het afmelden op de server niet bevestigen.')
            )

    @Slot()
    def cancelBrowse(self):
        self.req += 1

    @Slot(int, int, str)
    @Slot(int, int, str, bool)
    def browseOptions(self, sort, seen, genre, descending=None):
        self.sort = sort
        self.sortDescending = descending
        self.seen = seen
        self.genre = genre.strip()[:120]

    def decorate(self, items, *, resume=False):
        rr = []
        for i in items:
            r = dict(i)
            relay = self.relays.get(r['src'])
            if not relay:
                continue
            if r['src'] == 'plex':
                r['poster'] = relay.asset(r.get('posterPath'))
                r['backdrop'] = relay.asset(r.get('backdropPath'))
            else:
                r['poster'] = relay.url('poster', r['imgId'], r.get('posterVersion', ''))
                r['backdrop'] = relay.url('backdrop', r['backdropId'], r.get('backdropVersion', ''))
            if r.get('type') == 'Episode':
                r['episodeThumb'] = r['poster']
                if r['src'] == 'jellyfin' and r.get('imgId') == r['id'][2:] and r.get('posterVersion'):
                    r['episodeThumb'] = relay.url('episode', r['imgId'], r['posterVersion'])
            if resume and r.get('type') == 'Episode':
                if r['src'] == 'plex':
                    r['seriesPoster'] = relay.asset(r.get('seriesPosterPath'))
                elif r.get('seriesImgId'):
                    r['seriesPoster'] = relay.url('poster', quoteid(r['seriesImgId']), r.get('seriesPosterVersion', ''))
            r['rankingRating'] = ranking_rating(r)
            r['scoreText'] = '   ·   '.join(k + ' ' + v for k, v in r.get('scores', {}).items())
            rr.append(r)
        return rr

    @Property(int, notify=changed)
    def artworkSession(self):
        return self.epoch

    @Slot(str, result=bool)
    def mayRetainArtwork(self, source):
        relay = self.relays.get('plex')
        catalog = self.catalogs.get('plex')
        return bool(relay and catalog and relay.presented_asset(source) in catalog.live_art)

    def all_(self, field):
        # This entry is for GUI-thread consumers only. Workers receive their
        # own copy of the account mapping and an explicit provider preference.
        catalogs = tuple(self.catalogs.values())
        return merge_catalogues(catalogs, field, self.cataloguePreference)

    def homes(self):
        lib = self.all_('library')
        recent = self.all_('resume')
        rows = [
            ('resume', 'Verder kijken', recent[:30]),
            ('films', 'Nieuw in films', latest_titles(lib, 'Movie')),
            ('series', 'Nieuw in series', latest_titles(lib, 'Series')),
            ('top', 'Best beoordeeld', top_audience(lib)),
        ]
        return [dict(key=k, title=t, items=self.decorate(v, resume=k == 'resume')) for k, t, v in rows if v]

    @Slot()
    def homeSnapshot(self):
        self.homeLoaded.emit(self.homes())

    @Slot()
    def home(self):
        beta_log.emit('ui.browse', section='home')
        if not self.catalogs:
            return
        self.req += 1
        n = self.req
        epoch = self.epoch
        cats = tuple(self.catalogs.items())
        initial = self.homes()
        if initial or any(cat.snap for _, cat in cats):
            self.homeLoaded.emit(initial)
        if self.epoch != epoch or self.req != n:
            return

        def work():
            from concurrent.futures import ThreadPoolExecutor

            def ref(pair):
                try:
                    return pair[1].refresh() is not False
                except Exception as error:
                    log_failure('catalogue-refresh', error, provider=pair[0])
                    return False

            with ThreadPoolExecutor(max_workers=2) as ex:
                outcomes = list(ex.map(ref, cats))
            return all(outcomes)

        def ok(complete):
            rows = self.homes()
            beta_log.emit('ui.results', section='home', rows=sum(len(group['items']) for group in rows))
            self.homeLoaded.emit(rows)
            if not complete:
                self.failed.emit(
                    'refresh',
                    self.message(
                        'Niet alle bibliotheken konden worden vernieuwd. Laatst bekende titels blijven staan.'
                    ),
                )

        self.async_('browse', work, ok, lambda: n == self.req)

    @Slot(str, str, str, int)
    def fetch(self, section, id, query, start):
        beta_log.emit('ui.browse', section=section)
        self.req += 1
        n = self.req
        catalogs = dict(self.catalogs)
        if not catalogs:
            return
        preferred = self.cataloguePreference
        sort, seen, genre, descending = self.sort, self.seen, self.genre, self.sortDescending
        search = query.strip()

        def job():
            if section == 'children':
                kind = provider_for(id)
                cat = catalogs.get(kind)
                if cat is None:
                    raise UserMessage('De gekozen bron is niet beschikbaar.')
                return cat.children(id[2:])
            for kind, cat in catalogs.items():
                if not cat.snap:
                    try:
                        cat.refresh(wait_for_initial=True)
                    except Exception as error:
                        log_failure('catalogue-initial', error, provider=kind)
            found = filtered(
                merge_catalogues(catalogs.values(), 'library', preferred),
                section,
                query,
                sort,
                seen,
                genre,
                descending=descending if section in ('films', 'series') else None,
            )
            if section == 'search' and search:
                # Search owned episodes too, always on the account snapshot.
                matches = []
                for kind, cat in catalogs.items():
                    try:
                        if kind == 'jellyfin':
                            matches += jf_rows(
                                cat.c.items(
                                    Recursive='true', IncludeItemTypes='Episode', SearchTerm=search, Limit=120
                                ).get('Items', [])
                            )
                        elif kind in NETWORK:
                            matches += cat.episodes(search)
                        else:
                            matches += cat.c.convert(
                                [
                                    x
                                    for x in cat.c.browse('/search', {'query': search, 'limit': 120}).get(
                                        'Metadata', []
                                    )
                                    if x.get('type') == 'episode'
                                ]
                            )
                    except Exception as error:
                        log_failure('search-episodes', error, provider=kind)
                found += merge(matches, preferred)
            return found

        def loaded(rows):
            beta_log.emit('ui.results', section=section, rows=len(rows))
            # Relay URLs and Qt model updates belong on the GUI thread, after
            # async_ has checked both the account epoch and request number.
            if section in self.libraryModels:
                model = self.libraryModels[section]
                model.replace(rows)
                self.catalogueReady.emit(section, model)
            else:
                self.content.emit(section, self.decorate(rows), id, False)

        self.async_('browse', job, loaded, lambda: n == self.req)

    @Slot(str, str, str, 'QVariantList')
    def previewQuality(self, ticket, id, kind, copies):
        if not ticket or kind not in ('Movie', 'Episode', 'Series') or not provider_for(id):
            self.previews.cancel()
            return
        if provider_for(id) in NETWORK:
            self.previews.cancel()
            cat = self.catalogs.get(provider_for(id))
            if cat:
                try:
                    row = cat.row(id[2:])
                    self.previewReady.emit(
                        ticket,
                        dict(scope='Kwaliteit niet vermeld', labels=[], facts=dict(ratings=row.get('scores', {}))),
                    )
                except UserMessage:
                    pass
            return
        ids = tuple(dict.fromkeys([id] + [str(x) for x in copies[:5] if str(x).startswith(('p_', 'j_'))]))
        epoch = self.epoch
        catalogs = dict(self.catalogs)
        key = (epoch, kind, ids)

        def show(data):
            if self.epoch != epoch:
                return
            relay = self.relays.get('plex') if id.startswith('p_') else None
            if relay:
                facts = dict(data.get('facts') or {})
                if facts.get('cast'):

                    def photo(row):
                        src = row.get('photo') or ''
                        return relay.asset(src, 'cast') if src else ''

                    facts['cast'] = [dict(r, rawPhoto=r.get('photo', ''), photo=photo(r)) for r in facts['cast']]
                    data = dict(data, facts=facts)
            self.previewReady.emit(ticket, data)

        self.previews.request(
            key,
            lambda current: read_preview(catalogs, ids, kind, current),
            lambda _, data: self.done.emit(lambda: show(data)),
        )

    @Slot(str, str)
    def loadSeasonDetails(self, ticket, id):
        request = self.seasonRequest = object()
        if not ticket:
            self.seasonRequests.cancel()
            return
        epoch = self.epoch
        src = provider_for(id)
        catalog = self.catalogs.get(src)
        relay = self.relays.get(src)

        def valid():
            return (
                self.seasonRequest is request
                and self.epoch == epoch
                and self.catalogs.get(src) is catalog
                and self.relays.get(src) is relay
            )

        def show(data):
            if valid():
                self.seasonDetailsReady.emit(ticket, present_season(src, relay, data))

        self.seasonRequests.request(
            request,
            lambda current: read_season(src, catalog, relay is not None, id[2:], lambda: current() and valid()),
            lambda _, data: self.done.emit(lambda: show(data)),
        )

    @Slot(str, str, str, str)
    def loadPerson(self, ticket, actor_id, name, raw_photo):
        catalog = self.catalogs.get('plex')
        relay = self.relays.get('plex')
        if not catalog or not relay or not re.fullmatch(r'[0-9]{1,24}', actor_id):
            self.personReady.emit(ticket, {'titles': []})
            return
        epoch = self.epoch

        def active():
            return epoch == self.epoch and self.catalogs.get('plex') is catalog

        def titles():
            try:
                return library_credits(catalog.c, actor_id, name)
            except (OSError, ValueError, TypeError, KeyError):
                return []

        def show(rows):
            decorated = self.decorate(rows)
            for record in decorated:
                if record.get('creditRole'):
                    record['creditCaption'] = record['creditRole']
            self.personReady.emit(
                ticket, dict(titles=decorated, portrait=relay.asset(raw_photo, 'castfull') if raw_photo else '')
            )

        self.async_('person', titles, show, active)
        self.async_(
            'person',
            lambda: public_profile(name[:120], raw_photo),
            lambda data: self.personReady.emit(ticket, data) if data else None,
            active,
        )

    @Slot(str, bool)
    def markPlexWatched(self, id, watched):
        cat = self.catalogs.get('plex')
        if not cat or not re.fullmatch(r'p_[0-9]{1,24}', id):
            self.watchStatusReady.emit(id, {}, self.message('Dit item kan niet als bekeken worden gemarkeerd.'))
            return
        epoch = self.epoch

        def job():
            try:
                data = cat.c.set_watched(id[2:], watched)
                cat.apply_watch_status(id, data)
                return data, ''
            except (OSError, ValueError, TypeError, KeyError):
                return {}, 'Plex kon de bekekenstatus niet bevestigen.'

        def ok(result):
            data, error = result
            if data:
                self.previews.cancel()
            self.watchStatusReady.emit(id, data, self.message(error))
            if data:

                def refresh_resume():
                    try:
                        return cat.refresh_watch_resume()
                    except (OSError, ValueError, TypeError, KeyError) as error:
                        log_failure('watch-resume', error, provider='plex')
                        return False

                self.async_(
                    'watchResume',
                    refresh_resume,
                    lambda changed: self.watchHomeRefreshed.emit() if changed else None,
                    lambda: self.epoch == epoch and self.catalogs.get('plex') is cat,
                )

        self.async_('watch', job, ok, lambda: self.epoch == epoch and self.catalogs.get('plex') is cat)

    @Slot(int, str)
    def lookupNextEpisode(self, ticket, id):
        src = provider_for(id)
        catalog = self.catalogs.get(src)
        if not catalog:
            return

        def work():
            # Discovery is optional and must never disrupt current playback.
            try:
                return next_episode(catalog, id[2:])
            except (OSError, ValueError, TypeError, KeyError):
                return {}

        def ok(row):
            rows = self.decorate([row]) if row else []
            self.nextEpisodeReady.emit(ticket, rows[0] if rows else {})

        self.async_('nextEpisode', work, ok)

    @Slot(int, str)
    def lookupEpisodeShelf(self, ticket, id):
        src = provider_for(id)
        catalog = self.catalogs.get(src)
        if not catalog:
            self.episodeShelfReady.emit(ticket, [])
            return
        req = self.playReq

        def work():
            try:
                return season_episodes(catalog, id[2:])
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                return []

        self.async_(
            'episodeShelf',
            work,
            lambda rows: self.episodeShelfReady.emit(ticket, rows),
            lambda: req == self.playReq and self.playing is not None,
        )

    @Property(str, notify=changed)
    def playbackQuality(self):
        return self.selectedQuality

    @Slot(str)
    def preparePlay(self, id):
        self.preparePlayWithCopies(id, [])

    @Slot(str, 'QVariantList')
    def preparePlayWithCopies(self, id, hints):
        self._prepare_with_subtitle(id, hints, '', False)

    @Slot(str, 'QVariantList', str, bool)
    def preparePlayWithSubtitle(self, id, hints, key, software):
        self._prepare_with_subtitle(id, hints, key, software)

    @Slot(result=str)
    def playbackItemId(self):
        if not self.playing:
            return ''
        return getattr(self, 'resolvedPlaybackId', '')

    @Slot(result='QVariantMap')
    def playbackSubtitleChoice(self):
        return getattr(self, 'requestedSubtitle', {})

    def _prepare_with_subtitle(self, id, hints, key, software):
        self._releaseNetworkPlayback()
        self.requestedSubtitle = {}
        self.pendingLaunch = None
        self.playReq += 1
        req = self.playReq
        src = provider_for(id)
        started = time.monotonic() if beta_log.enabled() else None
        mode = getattr(self, 'beta_player_mode', 'qt')
        beta_log.emit('playback.request', provider=src, mode=mode)
        if src in NETWORK:
            self._prepareNetwork(id, req, started, mode)
            return
        catalogs = {kind: cat for kind, cat in self.catalogs.items() if kind not in NETWORK}
        relays = dict(self.relays)
        preference = self.cataloguePreference
        preferred_source = self.preferred
        native_dolby_vision = self.native_dolby_vision
        if not (src in catalogs and id.startswith(('p_', 'j_'))):
            self.failed.emit('play', self.message('De gekozen bron is niet beschikbaar.'))
            return
        rid = quoteid(id[2:])
        hints = tuple(str(x) for x in hints[:6])

        def work():
            return resolve_quality(
                catalogs,
                src,
                rid,
                preference,
                hints,
                original_only=bool(key) or getattr(self, 'hdr_source_preview', False),
                preferred_source=preferred_source,
                native_dolby_vision=native_dolby_vision,
            )

        def ok(v):
            choice, name, ms = v
            c = catalogs[choice.provider].c
            relay = relays[choice.provider]
            extras = []
            plex = choice.provider == 'plex'
            for st in choice.streams:
                if plex:
                    path = plex_text_sidecar(st)
                    if str(st.get('streamType')) == '3' and path:
                        extras.append((self.sidecarLabel(st, True), path))
                elif (
                    st.get('Type') == 'Subtitle'
                    and st.get('IsExternal')
                    and st.get('IsTextSubtitleStream', True)
                    and isinstance(st.get('Index'), int)
                ):
                    # Prefer the source text before a lossy WebVTT conversion
                    # can discard drawing controls but retain their coordinates.
                    codec = str(st.get('Codec', '')).lower()
                    ext = codec if codec in ('ass', 'ssa') else 'vtt'
                    extras.append(
                        (
                            self.sidecarLabel(st),
                            '/Videos/'
                            + choice.id
                            + '/'
                            + choice.version_id
                            + '/Subtitles/'
                            + str(st['Index'])
                            + '/0/Stream.'
                            + ext,
                        )
                    )
            if key:
                try:
                    self.requestedSubtitle = subtitle_selection(
                        choice.streams, key, [path for _, path in extras], software
                    )
                except ValueError as ex:
                    self.failed.emit('play', self.errorMessage(ex, 'Het gekozen ondertitelspoor is niet beschikbaar.'))
                    return
            if plex:
                url = relay.asset(choice.route, 'part')
                report = dict(ItemId=choice.id, Duration=choice.item.duration)
            else:
                url = relay.stream(choice.id, choice.version_id)
                report = dict(
                    ItemId=choice.id,
                    MediaSourceId=choice.version_id,
                    PlaySessionId=choice.session,
                    PlayMethod='DirectPlay',
                    CanSeek=True,
                )
            self.trackInfo = self.trackLabels(choice.streams, plex)
            self.externalTracks = extras
            self.subid += 1
            self.sub = Track([])
            self.resolvedPlaybackId = ('p_' if plex else 'j_') + choice.id
            self.playing = (c, report)
            self.selectedQuality = choice.video.label(choice.provider, native_dolby_vision=native_dolby_vision)
            self.sourceCadence = (url, stream_rate(choice.streams, plex))
            if started is not None:
                beta_log.emit(
                    'playback.resolved',
                    provider=choice.provider,
                    mode=mode,
                    codec=getattr(choice.video, 'codec', ''),
                    range='Dolby Vision'
                    if getattr(choice.video, 'dolby_vision', False)
                    else getattr(choice.video, 'hdr', ''),
                    width=getattr(choice.video, 'width', 0),
                    height=getattr(choice.video, 'height', 0),
                    cadence=beta_log.cadence_label(self.sourceCadence[1]),
                    ms=round((time.monotonic() - started) * 1000),
                )
            self.sdrSource = (url, prefers_planar_sdr(choice))
            self.changed.emit()
            self.playReady.emit(url, name, ms)
            if choice.item.type == 'episode':
                session = self.playing

                def intro_work():
                    try:
                        return intro_segments(choice.provider, c, choice.id, choice.version_id)
                    except (OSError, ValueError, TypeError, KeyError, AttributeError):
                        return []

                self.async_(
                    'intro',
                    intro_work,
                    lambda marks: self.introSegmentsReady.emit(url, marks),
                    lambda: req == self.playReq and self.playing is session,
                )

        self.async_('play', work, ok, lambda: req == self.playReq)

    def _prepareNetwork(self, id, req, started, mode):
        src = provider_for(id)
        cat, relay = self.catalogs.get(src), self.relays.get(src)
        if not cat or not relay:
            self.failed.emit('play', self.message('De gekozen bron is niet beschikbaar.'))
            return
        rid = quoteid(id[2:])

        def ok(row):
            url = relay.url('play', rid)
            if not url:
                self.failed.emit('play', self.message('De gekozen bron is niet beschikbaar.'))
                return
            self.playing = (cat, dict(ItemId=rid))
            self.trackInfo = {}
            self.externalTracks = []
            self.subid += 1
            self.sub = Track([])
            self.resolvedPlaybackId = id
            self.selectedQuality = src.upper()
            self.sourceCadence = (url, 0)
            self.sdrSource = (url, False)
            if started is not None:
                beta_log.emit(
                    'playback.resolved', provider=src, mode=mode, ms=round((time.monotonic() - started) * 1000)
                )
            self.changed.emit()
            self.playReady.emit(url, row['title'], 0)

        self._network_playback = cat
        cat.playback_active.set()
        self.async_('play', lambda: cat.available(rid), ok, lambda: req == self.playReq)

    @Slot(result='QVariantList')
    def extraTracks(self):
        return [t for t, _ in self.externalTracks]

    @Slot(int)
    def pickSubtitle(self, index):
        self.subid += 1
        generation = self.subid
        self.sub = Track([])
        if not self.playing or not (0 <= index < len(self.externalTracks)):
            return
        c = self.playing[0]
        path = self.externalTracks[index][1]

        def job():
            paths = [path]
            if path.endswith(('/Stream.ass', '/Stream.ssa')):
                paths.append(path[:-3] + 'vtt')
            for candidate in paths:
                try:
                    with c.request(candidate, headers={'Accept': 'text/vtt, */*'}) as f:
                        raw = f.read(4 * 1024 * 1024 + 1)
                except urllib.error.HTTPError as error:
                    if candidate != paths[-1] and error.code in (400, 404, 406, 415):
                        continue
                    raise
                if len(raw) > 4 * 1024 * 1024:
                    raise UserMessage('Het ondertitelbestand is te groot.')
                encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
                cues = parse(raw.decode(encoding, errors='replace'))
                if cues:
                    return Track(cues)
            raise UserMessage('Geen leesbare ondertitels in dit spoor.')

        self.async_('subs', job, lambda v: setattr(self, 'sub', v), lambda: generation == self.subid)

    @Slot(int, result=str)
    def subtitleAt(self, ms):
        return self.sub.at(ms)

    @Slot(str, int, bool)
    def report(self, event, ms, paused):
        if self.playing and event in ('', '/Progress', '/Stopped'):
            c, p = self.playing
            beta_log.emit(
                'playback.report',
                provider=c.kind if isinstance(c, NetworkCatalogue) else 'plex' if isinstance(c, Plex) else 'jellyfin',
                state='stopped' if event == '/Stopped' else ('progress' if event == '/Progress' else 'started'),
            )
            self.reports.put((c, event, dict(p, PositionTicks=max(0, ms) * 10000, IsPaused=paused)))
            if event == '/Stopped':
                self._endPlayback()

    @Slot(result='QVariantList')
    def genres(self):
        return sorted({str(g) for row in self.all_('library') for g in row.get('genres', [])}, key=str.casefold)

    @Property(str, notify=changed)
    def activeExternal(self):
        return self.ext

    @Slot()
    def returnHere(self):
        if self.pads:
            self.pads.active = True
        if not self.proc:
            return
        try:
            from .launch import validate_argv

            path = self.cfg.parent / 'apps.json'
            if not path.is_file() or path.is_symlink() or path.stat().st_mode & 0o022:
                return
            cmd = json.loads(path.read_text()).get('returnCommands', {}).get(self.ext)
            if cmd:
                argv = validate_argv(cmd)
                QProcess.startDetached(argv[0], argv[1:])
        except (ValueError, OSError):
            self.failed.emit('launch', self.message('De ingestelde terugkeeropdracht kon niet starten.'))

    @Slot(str)
    def launch(self, app):
        if self.mediaScreenActive:
            return
        # Let any in-flight HDMI mode restore finish
        # before the external process takes the screen, without blocking Qt.
        self.cadence.release()
        if self.cadence.restoring():
            if self.pendingLaunch != app:
                self.pendingLaunch = app
                QTimer.singleShot(60, lambda: self._launchAfterRestore(app))
            return
        self.pendingLaunch = None
        if self.proc and self.ext == app:
            self.childStarted.emit(app)
            return
        if self.proc:
            self.failed.emit(
                'launch', self.message('Er draait al een externe app. Sluit die eerst af om een andere te starten.')
            )
            return
        try:
            argv = resolve(app, self.cfg.parent / 'apps.json')
        except Exception as exc:
            self.failed.emit('launch', self.errorMessage(exc, 'De toepassing kon niet starten.'))
            return
        import subprocess

        try:
            p = subprocess.Popen(
                argv,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            self.failed.emit('launch', self.message('De toepassing kon niet starten.'))
            return
        self.proc = p
        self.ext = app
        self.changed.emit()
        if self.pads:
            self.pads.active = False
        self.childStarted.emit(app)
        timer = QTimer(self)
        timer.setInterval(160)

        def poll():
            if p.poll() is None:
                return
            timer.stop()
            timer.deleteLater()
            if self.proc != p:
                return
            self.proc = None
            self.ext = ''
            self.changed.emit()
            if self.pads:
                self.pads.active = True
            self.restored.emit(app)
            self.nudgeFocus()
            if p.returncode:
                self.failed.emit(
                    'launch', self.message(getattr(p, 'exit_message', 'De externe app is afgesloten met een fout.'))
                )

        timer.timeout.connect(poll)
        timer.start()

    def _launchAfterRestore(self, app):
        if self.pendingLaunch != app:
            return
        self.pendingLaunch = None
        self.launch(app)

    def close(self):
        self.cancelSmbShares()
        self.seasonRequest = None
        self.seasonRequests.cancel()
        beta_log.emit('app.stop')
        self._releaseNetworkPlayback()
        self.sdrOutput.route(False, None, None)
        self.pendingLaunch = None
        self.cadence.release()
        self.displayIdle.close()
        if self.pads:
            self.pads.close()
        for r in self.relays.values():
            r.close()
        for kind, cat in self.catalogs.items():
            if kind in NETWORK and cat:
                cat.discard(remove_cache=False)
        self.reports.put(None)


def native_settings_available(marker=Path('/etc/nachtzaal/native-ui-v1')):
    """New OS settings require the native services, not merely an updated app."""
    return marker.is_file()


def install_native_settings(context, app):
    """Expose native OS UI services, retaining QObject references at the caller."""
    native_settings = native_settings_available()
    context.setContextProperty('nativeHadesSubtitleAvailable', native_settings)
    wifi = network_config = date_time = None
    if native_settings:
        from .wifi import Wifi
        from .network_config import NetworkConfiguration
        from .date_time import DateTime

        wifi = Wifi()
        app.aboutToQuit.connect(wifi.cancel)
        network_config = NetworkConfiguration()
        app.aboutToQuit.connect(network_config.cancel)
        date_time = DateTime()
    context.setContextProperty('wifiBackend', wifi)
    context.setContextProperty('networkConfigBackend', network_config)
    context.setContextProperty('dateTimeBackend', date_time)
    return wifi, network_config, date_time


def main(existing_app=None, boot_ready=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--windowed', action='store_true')
    parser.add_argument('--no-gamepad', action='store_true')
    parser.add_argument('--self-check', action='store_true')
    engine = parser.add_mutually_exclusive_group()
    engine.add_argument('--film-os-player-socket', metavar='PATH')
    engine.add_argument('--film-os-sdr', action='store_true')
    engine.add_argument('--film-os-hdr-preview', action='store_true')
    args = parser.parse_args()
    app = existing_app or QGuiApplication(sys.argv[:1])
    app.setApplicationName('Marquee')
    app.setApplicationDisplayName('Marquee')
    app.setDesktopFileName('nl.tapvaro.MarqueeBeelink')
    app.setOrganizationName('Tapvaro')
    pointer = TVPointer(app)
    app.aboutToQuit.connect(pointer.close)
    can_match = (
        not (args.film_os_player_socket or args.film_os_sdr or args.film_os_hdr_preview)
        and not args.windowed
        and not args.self_check
        and app.platformName().startswith('wayland')
        and os.environ.get('XDG_SESSION_TYPE') == 'wayland'
        and 'kde' in os.environ.get('XDG_CURRENT_DESKTOP', '').lower().split(':')
    )
    b = Backend(allow_display=can_match)
    b.hdr_source_preview = args.film_os_hdr_preview
    b.pads = None if args.no_gamepad else Pads(b)
    e = QQmlApplicationEngine()
    e.rootContext().setContextProperty('hub', b)
    _settings_backends = install_native_settings(e.rootContext(), app)
    e.rootContext().setContextProperty('windowed', args.windowed)
    e.setUiLanguage(b.interfaceLanguage)

    def update_language():
        if e.uiLanguage() != b.interfaceLanguage:
            e.setUiLanguage(b.interfaceLanguage)

    b.changed.connect(update_language)
    from .film_os_player import FilmOSPlayer

    b.standalone_image = bool(args.film_os_player_socket) and Path('/opt/nachtzaal/bin/session').is_file()
    native = (
        FilmOSPlayer(args.film_os_player_socket, app, standalone_image=b.standalone_image)
        if args.film_os_player_socket
        else None
    )
    # Use one capability decision for both handoff and playback telemetry.
    b.native_dolby_vision = bool(native and native.native_dolby_vision)
    b.beta_player_mode = (
        native.beta_mode
        if native is not None
        else 'hdr-preview'
        if args.film_os_hdr_preview
        else 'software'
        if args.film_os_sdr
        else 'qt'
    )
    if not args.self_check:
        beta_log.emit('app.start', mode=b.beta_player_mode)
    if args.film_os_sdr or args.film_os_hdr_preview:
        from .film_os_sdr import SDRPlayer

        native = SDRPlayer(app, hdr_preview=args.film_os_hdr_preview)
        native.installFrameProvider(e)
    e.rootContext().setContextProperty('filmOSPlayer', native)
    if native is not None:
        app.aboutToQuit.connect(native.shutdown)
    e.load(QUrl.fromLocalFile(str(Path(__file__).parent / 'qml' / 'Main.qml')))
    if not e.rootObjects():
        return 2
    from .remote_keys import RemoteKeys

    window = e.rootObjects()[0]
    remote_keys = RemoteKeys(window)
    update_ready = os.environ.get('NACHTZAAL_UPDATE_READY')
    if update_ready:

        def mark_ready():
            if window.isVisible():
                Path(update_ready).touch(mode=0o600)

        def after_first_frame():
            window.frameSwapped.disconnect(after_first_frame)
            QTimer.singleShot(3000, mark_ready)

        window.frameSwapped.connect(after_first_frame, Qt.ConnectionType.QueuedConnection)
    if boot_ready is not None:
        window = e.rootObjects()[0]
        ready = False

        def overlay_done():
            nonlocal ready
            if ready:
                return
            ready = True
            window.frameSwapped.disconnect(overlay_done)
            boot_ready()

        window.frameSwapped.connect(overlay_done, Qt.ConnectionType.QueuedConnection)
        # A compositor that never emits a swap must not trap the UI under splash.
        QTimer.singleShot(2000, overlay_done)
    app.aboutToQuit.connect(b.close)
    if args.self_check:
        QTimer.singleShot(100, app.quit)
    result = app.exec()
    # Destroy the QML tree while its context objects (especially hub) still exist.
    e.deleteLater()
    app.sendPostedEvents(e, QEvent.Type.DeferredDelete)
    return result


if __name__ == '__main__':
    sys.exit(main())
