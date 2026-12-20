import { NextResponse } from 'next/server'

// On-time trigger for the evening F&O posts. GitHub starts this repo's scheduled workflows
// 5-21 hours late, but a workflow_dispatch starts within a minute. Vercel Cron (vercel.json)
// calls this route on weekday evenings with ?job=picks (main post) or ?job=both (option post,
// plus the main post if it is still missing). The workflow's first step exits in seconds when
// nothing is due, so an extra call is harmless.
//
// Needs two Vercel environment variables (Production):
//   CRON_SECRET        any long random string; Vercel sends it as "Authorization: Bearer <CRON_SECRET>"
//   GH_DISPATCH_TOKEN  fine-grained GitHub token, this repository only, permission "Actions: Read and write"

export const dynamic = 'force-dynamic'

const REPO = 'Amarlalsingh/trading-scanner'
const WORKFLOW = 'fno-picks.yml'

export async function GET(req: Request) {
  const secret = process.env.CRON_SECRET
  const token = process.env.GH_DISPATCH_TOKEN
  if (!secret || !token) {
    return NextResponse.json({ ok: false, error: 'not configured' }, { status: 503 })
  }
  if (req.headers.get('authorization') !== `Bearer ${secret}`) {
    return NextResponse.json({ ok: false, error: 'unauthorized' }, { status: 401 })
  }

  const asked = new URL(req.url).searchParams.get('job') || 'both'
  const job = ['picks', 'calls', 'both'].includes(asked) ? asked : 'both'

  const res = await fetch(`https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches`, {
    method: 'POST',
    headers: {
      Authorization: `Bearer ${token}`,
      Accept: 'application/vnd.github+json',
      'X-GitHub-Api-Version': '2022-11-28',
      'User-Agent': 'scanbreakout-cron',
    },
    body: JSON.stringify({ ref: 'main', inputs: { job } }),
    cache: 'no-store',
  })
  if (res.status !== 204) {
    const detail = (await res.text()).slice(0, 300)
    console.error('fno-dispatch failed', res.status, detail)
    return NextResponse.json({ ok: false, status: res.status, detail }, { status: 502 })
  }
  return NextResponse.json({ ok: true, dispatched: WORKFLOW, job, at: new Date().toISOString() })
}
