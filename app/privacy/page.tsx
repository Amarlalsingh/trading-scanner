export default function PrivacyPage() {
  return (
    <div className="max-w-2xl mx-auto px-4 py-10 h-[calc(100vh-48px)] overflow-y-auto scrollbar-hide">
      <h1 className="text-2xl font-bold mb-6">Privacy Policy</h1>
      <p className="text-label text-[var(--text-muted)] mb-6">Last updated: February 2026</p>

      <div className="space-y-6 text-body text-[var(--text-muted)] leading-relaxed">
        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">What we collect</h2>
          <p>When you sign in with Google, we receive your email address and name. We use this only to identify your account and personalise your watchlist.</p>
          <p className="mt-2">We do not collect payment information, phone numbers, or any sensitive personal data.</p>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">How we use your data</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>Your email is used to save your watchlist and preferences</li>
            <li>If you subscribe to email alerts, your email is used to send those alerts</li>
            <li>We use Google Analytics to understand how the product is used (anonymised)</li>
          </ul>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">What we don't do</h2>
          <ul className="list-disc pl-5 space-y-1">
            <li>We do not sell your data to third parties</li>
            <li>We do not share your email with advertisers</li>
            <li>We do not store your Google password</li>
          </ul>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Data storage</h2>
          <p>Your data is stored on Supabase (PostgreSQL) and Cloudflare infrastructure, both of which are industry-standard secure platforms.</p>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Deleting your data</h2>
          <p>To delete your account and all associated data, contact us at <a href="https://t.me/ScanTradeBot" className="text-accent hover:underline">@ScanTradeBot</a> on Telegram.</p>
        </section>

        <section>
          <h2 className="text-title font-semibold text-[var(--text)] mb-2">Contact</h2>
          <p>For any privacy concerns, reach us via <a href="https://t.me/ScanTradeBot" className="text-accent hover:underline">@ScanTradeBot</a> on Telegram.</p>
        </section>
      </div>
    </div>
  )
}
