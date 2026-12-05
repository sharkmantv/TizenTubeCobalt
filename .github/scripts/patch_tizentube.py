# Build script for the TizenTube Cobalt Android userscript bundle.
from pathlib import Path
import sys

root = Path(sys.argv[1])

def replace_once(path, old, new, label):
    source = path.read_text(encoding="utf-8")
    count = source.count(old)
    if count != 1:
        raise SystemExit(f"{label}: expected exactly one match, found {count}")
    path.write_text(source.replace(old, new, 1), encoding="utf-8")

sponsor = root / "features" / "sponsorblock.js"

replace_once(
    sponsor,
    """    const resp = await fetch(
      `${sponsorblockAPI}/skipSegments/${videoHash}?categories=${encodeURIComponent(
        JSON.stringify(categories)
      )}`
    );
    const results = await resp.json();
""",
    """    let results;
    try {
      const requestUrl = `${sponsorblockAPI}/skipSegments/${videoHash}?categories=${encodeURIComponent(
        JSON.stringify(categories)
      )}`;
      const response = await fetch(requestUrl);
      if (!response.ok) {
        throw new Error(`SponsorBlock API returned HTTP ${response.status}`);
      }
      results = await response.json();
      if (!Array.isArray(results)) {
        throw new Error('SponsorBlock API returned an invalid response');
      }
    } catch (err) {
      console.warn(this.videoID, 'SponsorBlock lookup failed:', err);
      this.segments = [];
      return;
    }
""",
    "SponsorBlock API error handling",
)

replace_once(
    sponsor,
    "if (isOldUI && sliderRect) {",
    "if (isOldUI && sliderRect && this.segmentsoverlay) {",
    "SponsorBlock overlay initialisation guard",
)

replace_once(
    sponsor,
    """    this.observer = new MutationObserver((mutations) => {
      mutations.forEach((m) => {""",
    """    this.observer = new MutationObserver((mutations) => {
      if (!this.segmentsoverlay) return;
      mutations.forEach((m) => {""",
    "SponsorBlock observer lifecycle guard",
)

replace_once(
    sponsor,
    """        if (document.querySelector('ytlr-progress-bar').getAttribute('hybridnavfocusable') === 'false') {""",
    """        const progressBar = document.querySelector('ytlr-progress-bar');
        if (progressBar && progressBar.getAttribute('hybridnavfocusable') === 'false') {""",
    "SponsorBlock progress bar null guard",
)

replace_once(
    sponsor,
    """    if (this.video.paused) {
      console.info(this.videoID, 'Currently paused, ignoring...');
      return;
    }

    // Sometimes timeupdate event (that calls scheduleSkip) gets fired right before
    // already scheduled skip routine below. Let's just look back a little bit
    // and, in worst case, perform a skip at negative interval (immediately)...
    const nextSegments = this.segments.filter(
      (seg) =>
        seg.segment[0] > this.video.currentTime - 0.3 &&
        seg.segment[1] > this.video.currentTime - 0.3
    );
""",
    """    if (!this.active || !this.video || !Array.isArray(this.segments) || !this.segments.length) {
      console.info(this.videoID, 'No active video or SponsorBlock segments, ignoring...');
      return;
    }

    if (this.video.paused) {
      console.info(this.videoID, 'Currently paused, ignoring...');
      return;
    }

    const currentTime = this.video.currentTime;
    const nextSegments = this.segments.filter(
      (seg) =>
        Array.isArray(seg.segment) &&
        Number.isFinite(seg.segment[0]) &&
        Number.isFinite(seg.segment[1]) &&
        seg.segment[1] > currentTime + 0.05
    );
""",
    "SponsorBlock seek-aware segment selection",
)

replace_once(
    sponsor,
    "      start - this.video.currentTime\n",
    "      Math.max(0, start - currentTime)\n",
    "SponsorBlock non-negative skip logging",
)

replace_once(
    sponsor,
    """    this.nextSkipTimeout = setTimeout(() => {
      if (this.video.paused) {""",
    """    this.nextSkipTimeout = setTimeout(() => {
      if (!this.active || !this.video || this.video.paused) {""",
    "SponsorBlock timeout lifecycle guard",
)

replace_once(
    sponsor,
    """        if (this.video.duration - end < 1) {
          this.video.currentTime = end - 1;
        } else this.video.currentTime = end;
        this.scheduleSkip();""",
    """        const targetTime = this.video.duration - end < 1
          ? Math.min(end, this.video.duration - 0.1)
          : end;
        if (targetTime > this.video.currentTime + 0.05) {
          this.video.currentTime = targetTime;
        }
        this.scheduleSkip();""",
    "SponsorBlock safe seek target",
)

replace_once(
    sponsor,
    """    this.video.addEventListener('timeupdate', this.scheduleSkipHandler);
    this.video.addEventListener('durationchange', this.durationChangeHandler);""",
    """    this.video.addEventListener('timeupdate', this.scheduleSkipHandler);
    this.video.addEventListener('seeked', this.scheduleSkipHandler);
    this.video.addEventListener('durationchange', this.durationChangeHandler);""",
    "SponsorBlock seeked listener",
)

replace_once(
    sponsor,
    """      this.video.removeEventListener('timeupdate', this.scheduleSkipHandler);
      this.video.removeEventListener(
        'durationchange',""",
    """      this.video.removeEventListener('timeupdate', this.scheduleSkipHandler);
      this.video.removeEventListener('seeked', this.scheduleSkipHandler);
      this.video.removeEventListener(
        'durationchange',""",
    "SponsorBlock seeked listener cleanup",
)

adblock = root / "features" / "adblock.js"

replace_once(
    adblock,
    "const origParse = JSON.parse;\n",
    """const AD_RENDERER_KEYS = new Set([
  'adSlotRenderer',
  'promotedVideoRenderer',
  'promotedSparklesWebRenderer',
  'compactPromotedVideoRenderer',
  'promotedItemRenderer',
  'inFeedAdLayoutRenderer',
  'displayAdRenderer',
  'instreamVideoAdRenderer',
  'companionAdRenderer',
  'playerAdRenderer',
  'adPlacementRenderer',
  'adLayoutRenderer',
  'videoAdRenderer',
  'searchVideoAdRenderer'
]);

function isAdRenderer(item) {
  if (!item || typeof item !== 'object') return false;
  if (item.lockupViewModel?.contentType === 'LOCKUP_CONTENT_TYPE_AD') return true;
  if (item.tileRenderer?.adClientParams?.isAd || item.tileRenderer?.isAd === true) return true;
  if (item.command?.reelWatchEndpoint?.adClientParams?.isAd) return true;
  return Object.keys(item).some((key) => AD_RENDERER_KEYS.has(key));
}

function removeAdRenderers(items) {
  return Array.isArray(items) ? items.filter((item) => !isAdRenderer(item)) : items;
}

const origParse = JSON.parse;
""",
    "additional YouTube ad renderer filters",
)

replace_once(
    adblock,
    """        r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.sectionListRenderer.contents =
          r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.sectionListRenderer.contents.filter(
            (elm) => !elm.adSlotRenderer
          );
""",
    """        r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.sectionListRenderer.contents =
          removeAdRenderers(r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.sectionListRenderer.contents);
""",
    "home feed ad filtering",
)

replace_once(
    adblock,
    "              (item) => !item.adSlotRenderer\n",
    "              (item) => !isAdRenderer(item)\n",
    "shelf item ad filtering",
)

replace_once(
    adblock,
    """      addLongPress(r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.gridRenderer.items);
""",
    """      if (adBlockEnabled) {
        r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.gridRenderer.items =
          removeAdRenderers(r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.gridRenderer.items);
      }
      addLongPress(r.contents.tvBrowseRenderer.content.tvSurfaceContentRenderer.content.gridRenderer.items);
""",
    "home grid ad filtering",
)

replace_once(
    adblock,
    """    if (r?.continuationContents?.horizontalListContinuation?.items) {
      deArrowify(r.continuationContents.horizontalListContinuation.items);
""",
    """    if (r?.continuationContents?.horizontalListContinuation?.items) {
      if (adBlockEnabled) {
        r.continuationContents.horizontalListContinuation.items =
          removeAdRenderers(r.continuationContents.horizontalListContinuation.items);
      }
      deArrowify(r.continuationContents.horizontalListContinuation.items);
""",
    "horizontal continuation ad filtering",
)

replace_once(
    adblock,
    """    if (r?.continuationContents?.gridContinuation?.items) {
      addLongPress(r.continuationContents.gridContinuation.items);
    }
""",
    """    if (r?.continuationContents?.gridContinuation?.items) {
      if (adBlockEnabled) {
        r.continuationContents.gridContinuation.items =
          removeAdRenderers(r.continuationContents.gridContinuation.items);
      }
      addLongPress(r.continuationContents.gridContinuation.items);
    }
""",
    "grid continuation ad filtering",
)

replace_once(
    adblock,
    """function processShelves(shelves, shouldAddPreviews = true) {
  for (const shelve of shelves) {
""",
    """function processShelves(shelves, shouldAddPreviews = true) {
  if (!Array.isArray(shelves)) return;
  if (configRead('enableAdBlock')) {
    for (let i = shelves.length - 1; i >= 0; i--) {
      if (isAdRenderer(shelves[i])) shelves.splice(i, 1);
    }
  }
  for (const shelve of shelves) {
""",
    "shelf collection ad filtering",
)



# VacuumTube parity: add SponsorBlock's "hook" category and use the direct
# video-ID lookup as a fallback when the hash-prefix endpoint returns no match.
replace_once(
    sponsor,
    "    'poi_highlight'\\n",
    "    'poi_highlight',\\n      'hook'\\n",
    "SponsorBlock hook category request",
)
replace_once(
    sponsor,
    """  poi_highlight: {
    color: '#9b044c',
    opacity: '0.7',
    name: t('sponsorblock.segments.poi_highlight') || 'highlight'
  }
""",
    """  poi_highlight: {
    color: '#9b044c',
    opacity: '0.7',
    name: t('sponsorblock.segments.poi_highlight') || 'highlight'
  },
  hook: {
    color: '#395699',
    opacity: '0.7',
    name: 'hook'
  }
""",
    "SponsorBlock hook segment style",
)
replace_once(
    sponsor,
    """    if (configRead('enableSponsorBlockMusicOfftopic')) {
      skippableCategories.push('music_offtopic');
    }
    return skippableCategories;
""",
    """    if (configRead('enableSponsorBlockMusicOfftopic')) {
      skippableCategories.push('music_offtopic');
    }
    if (configRead('enableSponsorBlockHook')) {
      skippableCategories.push('hook');
    }
    return skippableCategories;
""",
    "SponsorBlock hook automatic skipping",
)
config = root / "config.js"
replace_once(
    config,
    "  enableSponsorBlockPreview: true,\\n",
    "  enableSponsorBlockPreview: true,\\n  enableSponsorBlockHook: true,\\n",
    "enable SponsorBlock hook by default",
)
replace_once(
    sponsor,
    """    const result = results.find((v) => v.videoID === this.videoID);
""",
    """    let result = results.find((v) => v.videoID === this.videoID);
    if (!result) {
      try {
        const params = new URLSearchParams({
          videoID: this.videoID,
          service: 'YouTube',
          categories: JSON.stringify(categories)
        });
        const directResponse = await fetch(`${sponsorblockAPI}/skipSegments?${params.toString()}`);
        if (directResponse.ok) {
          const directResults = await directResponse.json();
          if (Array.isArray(directResults)) {
            result = {
              videoID: this.videoID,
              segments: directResults
            };
          }
        }
      } catch (err) {
        console.warn(this.videoID, 'SponsorBlock direct lookup failed:', err);
      }
    }
""",
    "SponsorBlock direct video-ID fallback",
)

updater = root / "features" / "updater.js"
replace_once(
    updater,
    """function checkForUpdates(showNoUpdateToast) {
    const currentAppVersion = window.h5vcc.tizentube.GetVersion();
""",
    """function isNewerVersion(candidate, current) {
    const parts = (value) => String(value).split('.').map((part) => {
        const match = part.match(/^\\d+/);
        return match ? Number(match[0]) : 0;
    });
    const next = parts(candidate);
    const installed = parts(current);
    for (let i = 0; i < Math.max(next.length, installed.length); i++) {
        const a = next[i] || 0;
        const b = installed[i] || 0;
        if (a > b) return true;
        if (a < b) return false;
    }
    return false;
}

function checkForUpdates(showNoUpdateToast) {
    const currentAppVersion = window.h5vcc.tizentube.GetVersion();
""",
    "semantic version comparison helper",
)
replace_once(
    updater,
    "            if (latestVersion !== currentAppVersion) {",
    "            if (isNewerVersion(latestVersion, currentAppVersion)) {",
    "prevent older upstream releases being offered as updates",
)

print("Patched SponsorBlock timing/recovery and expanded YouTube ad renderer filtering.")
