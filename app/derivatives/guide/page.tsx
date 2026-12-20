import Link from 'next/link'

export const metadata = {
  title: 'How to trade the F&O picks',
  description: 'How to read and act on the F&O picks posted on Telegram: sells, swing and long-term buys, stop-losses, call options and exits.',
}

function Step({ n, title, children }: { n: string; title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="text-title font-semibold text-[var(--text)] mb-2"><span className="text-[var(--text-muted)] font-mono mr-2">{n}</span>{title}</h2>
      {children}
    </section>
  )
}

const B = ({ children }: { children: React.ReactNode }) => <b className="text-[var(--text)]">{children}</b>

export default function GuidePage() {
  return (
    <div className="max-w-2xl mx-auto px-4 py-10 h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide">
      <h1 className="text-2xl font-bold mb-2">How to trade the F&amp;O picks</h1>
      <p className="text-body text-[var(--text-muted)] mb-6">
        The picks are posted on Telegram every trading evening. This page explains each part of the post and the rules the backtest followed.
      </p>

      <div className="space-y-7 text-body text-[var(--text-muted)] leading-relaxed">
        <Step n="0" title="What arrives each evening">
          <p>The main post comes around 5:30–6:30 pm IST, once NSE publishes the day&apos;s stock prices. It names the day to act on, for example &quot;MON 21 DEC · act at the 9:15 am open&quot;. Prices shown are that day&apos;s close.</p>
          <p>If a post ever arrives after the 9:15 am open, its first line says &quot;sent late&quot;. Check the live price before you act on it.</p>
          <ul className="list-disc pl-5 mt-2 space-y-1">
            <li><B>⛔ SELL</B>: picks posted earlier that should now be sold. If you don&apos;t own one, ignore the line.</li>
            <li><B>🛒 BUY · SWING</B>: new picks with a stop-loss (SL), strongest first.</li>
            <li><B>🛒 BUY · LONG-TERM</B> (Fridays): stocks in a strong weekly uptrend, held for weeks or months, with no stop-loss.</li>
            <li><B>🎯 OPTION</B>: a separate, later post (usually 7–8:30 pm, once NSE publishes option prices) with a call option on a new swing pick, for those who trade options. Some days there is none.</li>
            <li><B>📊 and 📋</B> (Fridays): every pick closed that week, losses included, and every pick still open.</li>
          </ul>
          <p className="mt-2">The same picks, with more detail, are on the <Link href="/derivatives" className="text-accent hover:underline">F&amp;O page</Link>.</p>
        </Step>

        <Step n="1" title="How much to put in (your decision)">
          <p>What the backtest used:</p>
          <ul className="list-disc pl-5 mt-1 space-y-1">
            <li>Half the capital for swing picks, half for long-term picks.</li>
            <li>5% of capital in each pick (₹50,000 per ₹10 lakh), at most 10 picks in each half. If you already hold 10 in that half, skip new buys.</li>
            <li>Shares bought for delivery (CNC), no futures and no leverage.</li>
          </ul>
        </Step>

        <Step n="2" title="At the 9:15 am open">
          <ul className="list-disc pl-5 space-y-1">
            <li><B>Sell</B> every stock in ⛔ SELL that you own. &quot;Stop-loss hit&quot; means your GTT should already have sold it; if it didn&apos;t, sell at the open.</li>
            <li><B>Buy</B> the picks you choose, at the open. If a stock opens below its SL, skip it.</li>
            <li>A pick that appears again while still open is your choice: hold what you have, or add.</li>
          </ul>
        </Step>

        <Step n="3" title="Right after buying a swing pick">
          <ul className="list-disc pl-5 space-y-1">
            <li>Set a <B>GTT stop-loss</B> (your broker&apos;s good-till-triggered sell order) at the SL price shown with the pick.</li>
            <li>Never move the SL lower. Long-term picks have no SL.</li>
          </ul>
        </Step>

        <Step n="4" title="While you hold">
          <ul className="list-disc pl-5 space-y-1">
            <li>A swing pick is sold at its SL, or after a <B>close 15% below its highest close</B> since we bought.</li>
            <li>A long-term pick is sold when its weekly uptrend ends; that is checked on Fridays.</li>
            <li>You don&apos;t need to track this: every sell is posted. No targets and no time limit; the big winners pay for everything.</li>
          </ul>
        </Step>

        <Step n="5" title="Call options (🎯 OPTION), optional">
          <ul className="list-disc pl-5 space-y-1">
            <li>A call (CE) about 5% above the stock price, on the first monthly expiry at least 15 days away. You can buy it instead of the shares.</li>
            <li><B>High risk</B>: a call can lose all you paid. 1 lot is the smallest quantity NSE allows; the post shows what it costs.</li>
            <li>Its SL is the call&apos;s price if the stock falls to its own SL. Sell at that SL, when we post SELL for the stock, or on the sell-by date shown, whichever comes first. Stock options settle by delivery, so never hold one to expiry.</li>
            <li>Use a limit order near the shown price; option prices jump around at the open.</li>
          </ul>
        </Step>

        <Step n="6" title="Once a year">
          <p>If you follow the tested split, move money between the two halves so they are equal again. Rebalancing yearly gave the same results as more often in testing.</p>
        </Step>

        <Step n="7" title="What to expect">
          <ul className="list-disc pl-5 space-y-1">
            <li>About 4 trades in 10 win. Most losers are stopped out; a few large winners make the year.</li>
            <li>Ten or more losing trades in a row happen, and the account fell 25–33% from its high at times in the backtest.</li>
            <li>Real results will likely be lower than the backtest: it uses today&apos;s F&amp;O stock list, and it ignores slippage, taxes and missed trades.</li>
            <li>Skipping picks is the most common way to fall behind the system: the one you skip may be the one that doubles.</li>
          </ul>
        </Step>

        <Step n="8" title="Never">
          <ul className="list-disc pl-5 space-y-1">
            <li>Add to a losing position.</li>
            <li>Ignore a sell or move an SL lower.</li>
            <li>Use leverage, or hold a stock option to expiry.</li>
            <li>Buy a stock that is not in the post because it &quot;looks similar&quot;.</li>
          </ul>
        </Step>

        <p className="text-label pt-2 border-t border-[var(--border)]">
          Research and education only, not investment advice. We are not registered with SEBI. Past and backtested results do not guarantee future returns. You are responsible for your own trades.
        </p>
      </div>
    </div>
  )
}
