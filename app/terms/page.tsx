export default function TermsPage() {
  return (
    <div className="max-w-2xl mx-auto px-4 py-10 h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide">
      <h1 className="text-2xl font-bold mb-6">Terms of Service</h1>
      <p className="text-label text-[var(--text-muted)] mb-6">Last updated: February 2026</p>

      <div className="space-y-6 text-body text-[var(--text-muted)] leading-relaxed">
        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Not financial advice</h2>
          <p>ScanBreakout is an educational tool for detecting chart patterns in NSE-listed stocks. Nothing on this platform constitutes investment advice, a recommendation to buy or sell any security, or a solicitation of any investment.</p>
          <p className="mt-2">ScanBreakout is not registered with SEBI as an investment advisor or research analyst. Use this tool at your own risk.</p>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">No guarantees</h2>
          <p>Past pattern detection results do not guarantee future performance. All signals shown are for educational purposes only. You are solely responsible for your trading decisions.</p>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Use of the service</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>You must be 18 years or older to use this service</li>
            <li>You may not use this service for any illegal purpose</li>
            <li>You may not scrape or redistribute our data without permission</li>
          </ul>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Availability</h2>
          <p>We make no guarantee of uptime or availability. The service may be interrupted for maintenance or due to circumstances beyond our control.</p>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Changes</h2>
          <p>We may update these terms at any time. Continued use of the service constitutes acceptance of the updated terms.</p>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Contact</h2>
          <p>For any questions, reach us via <a href="https://t.me/ScanTradeBot" className="text-accent hover:underline">@ScanTradeBot</a> on Telegram.</p>
        </section>
      </div>
    </div>
  )
}
