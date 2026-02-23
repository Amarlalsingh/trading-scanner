#!/usr/bin/env python3
"""
Spot-check pattern detection by visualizing patterns for random stocks.
Generates HTML charts to manually verify pattern quality.
"""
import os
import sys
import random
from datetime import datetime, timedelta
from supabase import create_client
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

# Load env
from dotenv import load_dotenv
load_dotenv()

SUPABASE_URL = os.getenv('SUPABASE_URL')
SUPABASE_KEY = os.getenv('SUPABASE_ANON_KEY')  # Changed from SUPABASE_KEY
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

def fetch_pattern_samples(pattern_name: str, limit: int = 5):
    """Fetch random samples of a pattern type."""
    response = supabase.table('signals').select('*').eq('pattern', pattern_name).order('created_at', desc=True).limit(100).execute()
    if not response.data:
        return []
    
    # Random sample
    samples = random.sample(response.data, min(limit, len(response.data)))
    return samples

def fetch_stock_data(symbol: str, days: int = 120):
    """Fetch historical data for a stock."""
    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)
    
    response = supabase.table('stock_data').select('*').eq('symbol', symbol).gte('date', start_date.strftime('%Y-%m-%d')).order('date').execute()
    
    if not response.data:
        return None
    
    df = pd.DataFrame(response.data)
    df['date'] = pd.to_datetime(df['date'])
    return df

def plot_pattern(signal: dict, df: pd.DataFrame, output_file: str):
    """Create candlestick chart with pattern overlay."""
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.03, row_heights=[0.7, 0.3])
    
    # Candlestick
    fig.add_trace(go.Candlestick(
        x=df['date'],
        open=df['open'],
        high=df['high'],
        low=df['low'],
        close=df['close'],
        name='Price'
    ), row=1, col=1)
    
    # Volume
    colors = ['red' if df['close'].iloc[i] < df['open'].iloc[i] else 'green' for i in range(len(df))]
    fig.add_trace(go.Bar(x=df['date'], y=df['volume'], name='Volume', marker_color=colors), row=2, col=1)
    
    # Pattern overlay
    extra = signal.get('extra', {})
    drawing_points = extra.get('drawing_points', [])
    
    if drawing_points:
        dates = [pd.to_datetime(p['date']) for p in drawing_points]
        prices = [p['price'] for p in drawing_points]
        
        fig.add_trace(go.Scatter(
            x=dates,
            y=prices,
            mode='lines+markers',
            name='Pattern',
            line=dict(color='blue', width=2),
            marker=dict(size=8, color='blue')
        ), row=1, col=1)
    
    # Add neckline if exists
    if 'neckline' in extra:
        fig.add_hline(y=extra['neckline'], line_dash="dash", line_color="orange", annotation_text="Neckline", row=1, col=1)
    
    # Add current price line
    fig.add_hline(y=signal['buy_price'], line_dash="dot", line_color="purple", annotation_text="Current", row=1, col=1)
    
    # Add stop loss and target
    fig.add_hline(y=signal['stop_loss'], line_dash="dash", line_color="red", annotation_text="SL", row=1, col=1)
    fig.add_hline(y=signal['target_price'], line_dash="dash", line_color="green", annotation_text="Target", row=1, col=1)
    
    # Layout
    title = f"{signal['symbol']} - {signal['pattern']} ({extra.get('status', 'N/A')})<br>"
    title += f"RR: {signal['risk_reward']:.2f} | Quality: {extra.get('quality', 'N/A')}"
    
    fig.update_layout(
        title=title,
        xaxis_rangeslider_visible=False,
        height=800,
        showlegend=True
    )
    
    fig.write_html(output_file)
    print(f"✓ Created: {output_file}")

def main():
    patterns = [
        'Cup & Handle',
        'Bull Flag',
        'Bear Flag',
        'Head & Shoulders',
        'Inverse Head & Shoulders',
        'Double Top',
        'Double Bottom'
    ]
    
    output_dir = 'pattern_spotcheck'
    os.makedirs(output_dir, exist_ok=True)
    
    for pattern in patterns:
        print(f"\n📊 Checking: {pattern}")
        samples = fetch_pattern_samples(pattern, limit=5)
        
        if not samples:
            print(f"  ⚠️  No samples found")
            continue
        
        print(f"  Found {len(samples)} samples")
        
        for i, signal in enumerate(samples, 1):
            symbol = signal['symbol']
            df = fetch_stock_data(symbol)
            
            if df is None or len(df) < 20:
                print(f"  ⚠️  No data for {symbol}")
                continue
            
            filename = f"{output_dir}/{pattern.replace(' ', '_')}_{i}_{symbol}.html"
            plot_pattern(signal, df, filename)
    
    print(f"\n✅ Spot-check complete! Open files in: {output_dir}/")
    print(f"   Review charts to verify pattern quality")

if __name__ == '__main__':
    main()
