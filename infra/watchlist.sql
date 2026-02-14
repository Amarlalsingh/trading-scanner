-- Create watchlist table
create table if not exists watchlist (
  symbol text primary key,
  added_at timestamptz default now()
);

-- Seed watchlist
insert into watchlist (symbol) values
('APOLLOHOSP'),('MAXHEALTH'),('FORTIS'),('ASIANPAINT'),('CDSL'),
('TRENT'),('BAJFINANCE'),('VBL'),('SHRIRAMFIN'),('INDUSINDBK'),
('ICICIBANK'),('KPITTECH'),('COFORGE'),('JSWSTEEL'),('PERSISTENT'),
('TVSMOTOR'),('GRASIM'),('M&M'),('EICHERMOT'),('MARUTI'),
('BSE'),('POLYCAB'),('KEI'),('IDFCFIRSTB'),('FEDERALBNK'),
('SONACOMS'),('NATIONALUM'),('ANGELONE'),('NUVAMA'),('MCX'),
('KAYNES'),('KALYANKJIL'),('V2RETAIL'),('JSLL'),('ISHARE'),
('MANORAMA'),('SBFC'),('YATHARTH'),('SKYGOLD'),('PNGJL'),
('CARTRADE'),('TIMEX'),('ZOMATO'),('BLACKBUCK'),('ETHOS'),
('CREDITACC'),('ARMANFIN'),('DOMS'),('EFCIL'),('AVL'),
('CAPRIGLO'),('VINTCOFE'),('SAMBHV'),('KRBL'),('HOACFOOD'),
('KRISHIVAL'),('TEMBO'),('CELLECOR'),('PCJEWELLER'),('TMPV')
on conflict (symbol) do nothing;
