"""Generate market summary PNG for Telegram/social sharing.

Creates a dark-themed image with:
- Market regime badge
- Breadth bars (% above 200/50/20 SMA)
- Highs vs Lows
- Top 3 breakout signals
- Sector rotation quadrants
"""
import io
import logging
import tempfile
import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches

logger = logging.getLogger("market_image")

BG = '#0e1117'
SURFACE = '#131722'
TEXT = '#d1d4dc'
MUTED = '#6a6d78'
BULL = '#26a69a'
BEAR = '#ef4444'
ACCENT = '#60a5fa'


def generate_market_summary(breadth: dict, sectors: list, signals: list, nifty_close: float, nifty_change: float) -> bytes | None:
    """Generate market summary PNG. Returns bytes or None."""
    try:
        fig, axes = plt.subplots(2, 2, figsize=(8, 5), facecolor=BG,
                                  gridspec_kw={'height_ratios': [1.2, 1], 'hspace': 0.35, 'wspace': 0.3})
        for ax in axes.flat:
            ax.set_facecolor(BG)
            ax.tick_params(colors=MUTED, labelsize=7)
            for spine in ax.spines.values():
                spine.set_visible(False)

        # ── Top Left: Regime + Nifty ──
        ax = axes[0, 0]
        ax.set_xlim(0, 10)
        ax.set_ylim(0, 10)
        ax.set_xticks([])
        ax.set_yticks([])

        hl = breadth.get('hl_ratio', 0)
        p50 = breadth.get('above_50_pct', 0)
        regime = 'STRONG' if hl >= 2 and p50 >= 55 else 'HEALTHY' if hl >= 1 and p50 >= 45 else 'MIXED' if p50 >= 35 else 'WEAK'
        regime_color = BULL if regime in ('STRONG', 'HEALTHY') else '#eab308' if regime == 'MIXED' else BEAR

        ax.text(0.5, 9, 'MARKET REGIME', fontsize=8, color=MUTED, fontweight='bold')
        ax.text(0.5, 7, regime, fontsize=20, color=regime_color, fontweight='bold')
        ax.text(0.5, 5.5, f'Nifty 50: {nifty_close:,.0f} ({nifty_change:+.2f}%)', fontsize=9, color=TEXT)
        ax.text(0.5, 4, f'{breadth.get("new_52w_highs", 0)} highs / {breadth.get("new_52w_lows", 0)} lows', fontsize=8, color=MUTED)
        ax.text(0.5, 3, f'{breadth.get("advancing", 0)} advancing / {breadth.get("declining", 0)} declining', fontsize=8, color=MUTED)

        # ── Top Right: Breadth bars ──
        ax = axes[0, 1]
        labels = ['> 200 SMA', '> 50 SMA', '> 20 SMA']
        values = [breadth.get('above_200_pct', 0), breadth.get('above_50_pct', 0), breadth.get('above_20_pct', 0)]
        colors = [BULL if v >= 55 else '#eab308' if v >= 40 else BEAR for v in values]
        y_pos = range(len(labels))

        ax.barh(y_pos, values, color=colors, height=0.5, alpha=0.7)
        ax.set_yticks(y_pos)
        ax.set_yticklabels(labels, fontsize=8, color=TEXT)
        ax.set_xlim(0, 100)
        ax.set_title('Breadth', fontsize=9, color=MUTED, fontweight='bold', loc='left')
        for i, v in enumerate(values):
            ax.text(v + 1, i, f'{v}%', fontsize=8, color=TEXT, va='center')
        ax.invert_yaxis()

        # ── Bottom Left: Top breakouts ──
        ax = axes[1, 0]
        ax.set_xlim(0, 10)
        ax.set_ylim(0, 10)
        ax.set_xticks([])
        ax.set_yticks([])

        breakouts = [s for s in signals if s.get('drawing', {}).get('status') in ('BREAKOUT', '52W_BREAKOUT')]
        breakouts.sort(key=lambda s: s.get('confidence', 0), reverse=True)
        ax.text(0.3, 9.2, 'TOP BREAKOUTS', fontsize=8, color=MUTED, fontweight='bold')

        for i, s in enumerate(breakouts[:4]):
            y = 7.5 - i * 2
            sig_color = BULL if s.get('signal_type') == 'BUY' else BEAR
            ax.text(0.3, y, s['symbol'], fontsize=9, color=TEXT, fontweight='bold')
            ax.text(5, y, s.get('pattern', ''), fontsize=7, color=MUTED)
            rr = s.get('risk_reward', 0)
            if rr:
                ax.text(9, y, f'R:R {rr}', fontsize=7, color=sig_color, ha='right')

        if not breakouts:
            ax.text(5, 5, 'No breakouts today', fontsize=9, color=MUTED, ha='center')

        # ── Bottom Right: Sector rotation ──
        ax = axes[1, 1]
        ax.set_xlim(0, 10)
        ax.set_ylim(0, 10)
        ax.set_xticks([])
        ax.set_yticks([])
        ax.text(0.3, 9.2, 'SECTOR ROTATION', fontsize=8, color=MUTED, fontweight='bold')

        # Compute quadrants
        nifty_sector = next((s for s in sectors if s.get('sector') == 'Nifty 50'), None)
        nifty_1m = 0
        if nifty_sector:
            wc = nifty_sector.get('weekly_changes', [])
            nifty_1m = wc[2] if len(wc) > 2 else wc[1] if len(wc) > 1 else 0

        quads = {'leading': [], 'improving': [], 'weakening': [], 'lagging': []}
        for s in sectors:
            name = s.get('sector', '')
            if name == 'Nifty 50' or 'Midcap' in name or 'Smallcap' in name:
                continue
            wc = s.get('weekly_changes', [])
            if len(wc) < 2:
                continue
            perf = wc[2] if len(wc) > 2 else wc[1]
            rs = perf - nifty_1m
            mom = wc[0] - wc[1]
            q = 'leading' if rs >= 0 and mom >= 0 else 'weakening' if rs >= 0 else 'improving' if mom >= 0 else 'lagging'
            short_name = name.replace('Nifty ', '').replace('NIFTY ', '')
            quads[q].append(short_name)

        quad_meta = [
            ('leading', '🟢', BULL, 0.3, 7.5),
            ('weakening', '🟡', '#eab308', 5.3, 7.5),
            ('improving', '🔵', ACCENT, 0.3, 4),
            ('lagging', '🔴', BEAR, 5.3, 4),
        ]
        for qname, icon, color, x, y in quad_meta:
            ax.text(x, y, f'{qname.upper()}', fontsize=7, color=color, fontweight='bold')
            items = quads.get(qname, [])[:3]
            for j, item in enumerate(items):
                ax.text(x, y - 0.9 - j * 0.8, item, fontsize=7, color=TEXT)

        # Title
        fig.suptitle('scanbreakout.com', fontsize=10, color=ACCENT, fontweight='bold', y=0.98)

        buf = io.BytesIO()
        fig.savefig(buf, format='png', dpi=150, bbox_inches='tight', facecolor=BG)
        plt.close(fig)
        buf.seek(0)
        return buf.getvalue()

    except Exception as e:
        logger.error("Market summary image failed: %s", e)
        return None


def upload_market_summary(png_bytes: bytes) -> str | None:
    """Upload to R2, return URL."""
    try:
        from .r2_storage import get_r2_client, BUCKET, ACCESS_KEY, PUBLIC_URL
        if not ACCESS_KEY:
            return None
        client = get_r2_client()
        key = 'charts/market_summary.png'
        with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as f:
            f.write(png_bytes)
            f.flush()
            client.upload_file(f.name, BUCKET, key,
                ExtraArgs={'ContentType': 'image/png', 'CacheControl': 'public, max-age=3600'})
            os.unlink(f.name)
        return f"{PUBLIC_URL}/{key}"
    except Exception as e:
        logger.error("Market summary upload failed: %s", e)
        return None
