import { createClient } from '@supabase/supabase-js'

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL || 'https://placeholder.supabase.co'
const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || 'placeholder-key'

// Proxy Supabase through Cloudflare Worker to bypass Indian ISP blocks
const proxyUrl = process.env.NEXT_PUBLIC_SUPABASE_PROXY_URL

// Custom auth domain routes OAuth callback through Cloudflare (fixes India block for login)
// Set NEXT_PUBLIC_SUPABASE_AUTH_URL=https://auth.scanbreakout.com after setting up custom domain
const customAuthUrl = process.env.NEXT_PUBLIC_SUPABASE_AUTH_URL

export const supabase = createClient(
  proxyUrl || supabaseUrl,
  supabaseAnonKey,
  {
    auth: {
      flowType: 'pkce',
      ...(customAuthUrl ? { url: customAuthUrl } : {}),
    },
    ...(proxyUrl ? { global: { headers: { 'x-supabase-proxy': '1' } } } : {}),
  }
)
