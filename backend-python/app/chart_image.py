"""Generate candlestick chart PNGs with pattern overlays for Telegram alerts.

Uses mplfinance for clean candlestick charts. Overlays:
- Pattern drawing points (cup curve, trendlines, flag poles)
- Breakout line (horizontal or sloped)
- Entry / SL / Target horizontal lines
"""
import os
import io
import logging
import tempfile
import pandas as pd
import mplfinance as mpf
import matplotlib
matplotlib.use('Agg')  # headless
import matplotlib.pyplot as plt

logger = logging.getLogger("chart_image")

# Dark theme matching the web UI
DARK_STYLE = mpf.make_mpf_style(
    base_mpf_style='nightclouds',
    marketcolors=mpf.make_marketcolors(
        up='#22c55e', down='#ef4444', edge='inherit',
        wick='inherit', volume='in', ohlc='i',
    ),
    facecolor='#0e1117', edgecolor='#1e222d',
    figcolor='#0e1117', gridcolor='#1e222d', gridstyle='-',
    y_on_right=True, rc={'font.size': 8},
)


def generate_signal_chart(symbol: str, signal: dict, candle_df: pd.DataFrame, days: int = 90) -> bytes | None:
    """Generate a PNG chart for a signal. Returns PNG bytes or None on failure."""
    try:
        df = candle_df.copy()
        df = df.sort_values('date' if 'date' in df.columns else 'ts')
        if 'date' in df.columns:
            df.index = pd.DatetimeIndex(df['date'])
        else:
            df.index = pd.DatetimeIndex(df['ts'])

        # Trim to last N days
        df = df.iloc[-days:]
        if len(df) < 20:
            return None

        # Ensure OHLCV columns
        for col in ['open', 'high', 'low', 'close', 'volume']:
            df[col] = pd.to_numeric(df[col], errors='coerce')
        df = df.dropna(subset=['open', 'high', 'low', 'close'])
        df = df.rename(columns={'open': 'Open', 'high': 'High', 'low': 'Low', 'close': 'Close', 'volume': 'Volume'})

        # Build overlay lines
        add_plots = []
        drawing = signal.get('drawing', {}) or {}

        # Breakout line
        bl = drawing.get('breakout_line', [])
        if bl and len(bl) >= 2:
            bl_series = _points_to_series(bl, df.index)
            if bl_series is not None:
                add_plots.append(mpf.make_addplot(bl_series, color='#3b82f6', width=1.2, linestyle='--'))

        # Entry / SL / Target horizontal lines
        hlines = {}
        colors = []
        if signal.get('buy_price'):
            hlines.setdefault('hlines', []).append(signal['buy_price'])
            colors.append('#3b82f6')
        if signal.get('target_price'):
            hlines.setdefault('hlines', []).append(signal['target_price'])
            colors.append('#22c55e')
        if signal.get('stop_loss'):
            hlines.setdefault('hlines', []).append(signal['stop_loss'])
            colors.append('#ef4444')

        hline_kwargs = {}
        if hlines.get('hlines'):
            hline_kwargs = dict(hlines=hlines['hlines'], colors=colors, linestyle='-.', linewidths=0.8)

        # Title
        status = drawing.get('status', '')
        pattern = signal.get('pattern', '')
        sig_type = signal.get('signal_type', '')
        title = f"{symbol} — {pattern}"
        if status:
            title += f" ({status})"

        plot_kwargs = dict(type='candle', style=DARK_STYLE, volume=True,
            title=title, figsize=(10, 5.5), returnfig=True,
            tight_layout=True, **hline_kwargs)
        if add_plots:
            plot_kwargs['addplot'] = add_plots

        fig, axes = mpf.plot(df, **plot_kwargs)

        # Add signal type badge
        ax = axes[0]
        badge_color = '#22c55e' if sig_type == 'BUY' else '#ef4444'
        ax.text(0.01, 0.97, sig_type, transform=ax.transAxes, fontsize=10,
                fontweight='bold', color=badge_color, va='top',
                bbox=dict(boxstyle='round,pad=0.3', facecolor=badge_color, alpha=0.15, edgecolor='none'))

        # Add entry/SL/target labels on right
        if signal.get('target_price'):
            ax.text(1.0, signal['target_price'], f" Target ₹{signal['target_price']}", transform=ax.get_yaxis_transform(),
                    fontsize=7, color='#22c55e', va='center')
        if signal.get('stop_loss'):
            ax.text(1.0, signal['stop_loss'], f" SL ₹{signal['stop_loss']}", transform=ax.get_yaxis_transform(),
                    fontsize=7, color='#ef4444', va='center')

        buf = io.BytesIO()
        fig.savefig(buf, format='png', dpi=150, bbox_inches='tight', facecolor='#0e1117')
        plt.close(fig)
        buf.seek(0)
        return buf.getvalue()

    except Exception as e:
        logger.error("Chart generation failed for %s: %s", symbol, e)
        return None


def _points_to_series(points: list, index: pd.DatetimeIndex) -> pd.Series | None:
    """Convert drawing points [{date, price}] to a pandas Series aligned with the chart index."""
    if not points or len(points) < 2:
        return None
    try:
        pts = [(pd.Timestamp(p['date']), p['price']) for p in points if p.get('date') and p.get('price')]
        if len(pts) < 2:
            return None

        # Create series with NaN, fill in known points, interpolate between
        series = pd.Series(float('nan'), index=index)
        for ts, price in pts:
            # Find nearest index
            diffs = abs(index - ts)
            nearest = diffs.argmin()
            series.iloc[nearest] = price

        # Interpolate between first and last known point
        first_valid = series.first_valid_index()
        last_valid = series.last_valid_index()
        if first_valid and last_valid:
            series.loc[first_valid:last_valid] = series.loc[first_valid:last_valid].interpolate()

        return series
    except Exception:
        return None


def upload_chart_to_r2(png_bytes: bytes, symbol: str, pattern: str) -> str | None:
    """Upload chart PNG to R2, return public URL."""
    try:
        from .r2_storage import get_r2_client, BUCKET, ACCESS_KEY, R2_PUBLIC_URL
        if not ACCESS_KEY:
            return None
        client = get_r2_client()
        key = f"charts/{symbol}_{pattern.replace(' ', '_').replace('&', 'and')}.png"
        with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as f:
            f.write(png_bytes)
            f.flush()
            client.upload_file(f.name, BUCKET, key,
                ExtraArgs={'ContentType': 'image/png', 'CacheControl': 'public, max-age=86400'})
            os.unlink(f.name)
        return f"{R2_PUBLIC_URL}/{key}"
    except Exception as e:
        logger.error("Chart upload failed: %s", e)
        return None
