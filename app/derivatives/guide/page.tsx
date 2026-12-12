import Link from 'next/link'

export const metadata = {
  title: 'How to trade the F&O picks',
  description: 'The daily routine for the F&O buy, sell and weekly momentum signals: sizing, orders, stops and exits.',
}

function Step({ n, title, children }: { n: string; title: string; children: React.ReactNode }) {
  return (
    <section>
      <h2 className="text-title font-semibold text-[var(--text)] mb-2"><span className="text-[var(--text-muted)] font-mono mr-2">{n}</span>{title}</h2>
      {children}
    </section>
  )
}

export default function GuidePage() {
  return (
    <div className="max-w-2xl mx-auto px-4 py-10 h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide">
      <h1 className="text-2xl font-bold mb-2">How to trade the F&amp;O picks</h1>
      <p className="text-body text-[var(--text-muted)] mb-6">
        A 10-minute evening routine. The rules below are the ones the backtest followed; the closer you follow them, the closer your results will be to it.
      </p>

      <div className="space-y-7 text-body text-[var(--text-muted)] leading-relaxed">
        <Step n="0" title="What arrives each evening">
          <p>Around 6:30 pm IST, Monday to Friday, on Telegram and on the <Link href="/derivatives" className="text-accent hover:underline">F&amp;O page</Link>:</p>
          <ul className="list-disc pl-5 mt-2 space-y-1">
            <li><b className="text-[var(--text)]">⛔ Sell</b>: earlier buys whose exit rule fired. Act on these first.</li>
            <li><b className="text-[var(--text)]">🟢 Buy at the open</b>: today&apos;s daily buys, ranked. ⭐ marks the strongest tier. 🔁 means the stock is still open from an earlier pick.</li>
            <li><b className="text-[var(--text)]">📈 Weekly momentum</b>: Fridays only (Monday after a Friday holiday). New buys and sells for the weekly system.</li>
            <li>Short setups, sector strength and 21 EMA names: context. You can ignore them and still follow this routine.</li>
          </ul>
        </Step>

        <Step n="1" title="Set up once">
          <ul className="list-disc pl-5 space-y-1">
            <li><b className="text-[var(--text)]">Split your capital in two halves</b>: one for daily buys, one for weekly momentum.</li>
            <li><b className="text-[var(--text)]">Each half is 10 equal positions.</b> With ₹10 lakh that is ₹5 lakh a half and ₹50,000 a stock. Never put more into one stock than one slot.</li>
            <li><b className="text-[var(--text)]">Buy shares for delivery (CNC)</b>, not futures or options. Futures lots are too big for this sizing, and leverage multiplies the falls: the backtest&apos;s worst fall was about −33% without any.</li>
            <li>Keep a simple sheet: stock, system (daily / weekly), buy date, price, SL.</li>
          </ul>
        </Step>

        <Step n="2" title="Every evening, sells first">
          <ul className="list-disc pl-5 space-y-1">
            <li>For every stock you own that is in <b className="text-[var(--text)]">⛔ Sell</b>, place an after-market (AMO) <b className="text-[var(--text)]">market sell</b> order. It fills at the next open.</li>
            <li>&quot;Hit its SL today&quot; means your SL order should already have sold it. If it did not (no SL order, or a gap), sell at the open.</li>
            <li>On Fridays, do the same for weekly momentum sells.</li>
          </ul>
        </Step>

        <Step n="3" title="Then buys">
          <ul className="list-disc pl-5 space-y-1">
            <li><b className="text-[var(--text)]">Free slots</b> = 10 minus the daily-buy stocks you hold after tonight&apos;s sells.</li>
            <li>Go down the buy list in order (1, 2, 3 …) and take as many as you have free slots. Skip any stock you already own; if it shows 🔁 and you bought it earlier, just keep your original SL.</li>
            <li>Place an AMO <b className="text-[var(--text)]">market buy</b> for one slot&apos;s worth of each. The backtest bought at the open; buying later in the day is a different trade.</li>
            <li>No free slots? Do nothing. Do not sell a holding to make room.</li>
            <li>Weekly momentum works the same way on Fridays, with its own 10 slots.</li>
          </ul>
        </Step>

        <Step n="4" title="Next morning, after the open">
          <ul className="list-disc pl-5 space-y-1">
            <li>For each new daily buy, set a <b className="text-[var(--text)]">GTT stop-loss sell</b> at the SL price shown with the pick (the lowest low of the last 10 sessions). Leave it in until you sell.</li>
            <li>Never move the SL lower. Weekly momentum buys have no SL; they are sold on the weekly signal.</li>
          </ul>
        </Step>

        <Step n="5" title="While you hold">
          <ul className="list-disc pl-5 space-y-1">
            <li>A daily buy is sold on the first of: the SL trading, or a <b className="text-[var(--text)]">close 15% below its highest close</b> since you bought (sell at the next open).</li>
            <li>You do not have to track this yourself: the ⛔ Sell block lists it, and the F&amp;O page shows every open buy with its SL and its &quot;sell on a close below&quot; level under <i>Held from earlier buys</i>.</li>
            <li>No targets and no time limit. The big winners pay for everything, so let them run.</li>
          </ul>
        </Step>

        <Step n="6" title="Once a year">
          <p>Move money between the two halves so they are equal again, and resize slots to a tenth of each half. Rebalancing yearly gave the same results as more often in testing.</p>
        </Step>

        <Step n="7" title="What to expect">
          <ul className="list-disc pl-5 space-y-1">
            <li>About 4 trades in 10 win. Most losers are stopped out; a few large winners make the year.</li>
            <li>Ten or more losing trades in a row happen. Falls of 25–33% from a peak happened in the 2011–2026 backtest.</li>
            <li>The backtest (about 30% a year for daily buys, 25% for weekly momentum) runs higher than real life: it uses today&apos;s F&amp;O stocks, ignores taxes and assumes fills at the open. Expect less.</li>
            <li>Skipping signals is the most common way to fall behind the system: the trade you skip may be the one that doubles.</li>
          </ul>
        </Step>

        <Step n="8" title="Never">
          <ul className="list-disc pl-5 space-y-1">
            <li>Add to a losing position.</li>
            <li>Ignore a sell or move an SL lower.</li>
            <li>Put more than one slot into a stock, or use leverage.</li>
            <li>Buy a stock that is not on today&apos;s list because it &quot;looks similar&quot;.</li>
          </ul>
        </Step>

        <p className="text-label pt-2 border-t border-[var(--border)]">
          Research and education only, not investment advice. Past and backtested results do not guarantee future returns. You are responsible for your own trades.
        </p>
      </div>
    </div>
  )
}
