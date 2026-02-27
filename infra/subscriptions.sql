-- Subscriptions table for Razorpay paywall
-- Run in Supabase SQL Editor

CREATE TABLE IF NOT EXISTS subscriptions (
  id uuid DEFAULT gen_random_uuid() PRIMARY KEY,
  email text NOT NULL,
  razorpay_payment_id text,
  razorpay_order_id text,
  plan text NOT NULL DEFAULT 'pro',
  status text NOT NULL DEFAULT 'active', -- active, cancelled, expired
  started_at timestamptz DEFAULT now(),
  expires_at timestamptz,
  created_at timestamptz DEFAULT now()
);

CREATE UNIQUE INDEX IF NOT EXISTS subscriptions_email_idx ON subscriptions(email);
CREATE INDEX IF NOT EXISTS subscriptions_status_idx ON subscriptions(status);

-- RLS: users can read their own subscription
ALTER TABLE subscriptions ENABLE ROW LEVEL SECURITY;
CREATE POLICY "Users can read own subscription" ON subscriptions
  FOR SELECT USING (email = auth.jwt() ->> 'email');
