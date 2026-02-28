import { createClient } from '@supabase/supabase-js'

const supabaseUrl = process.env.NEXT_PUBLIC_SUPABASE_URL || 'https://placeholder.supabase.co'
const supabaseAnonKey = process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY || 'placeholder-key'

// Proxy Supabase through Cloudflare Worker to bypass Indian ISP blocks
// Set NEXT_PUBLIC_SUPABASE_PROXY_URL in Vercel env vars once worker proxy is configured
const proxyUrl = process.env.NEXT_PUBLIC_SUPABASE_PROXY_URL

export const supabase = createClient(
  proxyUrl || supabaseUrl,
  supabaseAnonKey,
  proxyUrl ? {
    global: {
      headers: { 'x-supabase-proxy': '1' }
    }
  } : undefined
)
