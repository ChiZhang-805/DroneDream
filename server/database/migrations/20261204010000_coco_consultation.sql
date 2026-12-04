-- Free website consultation has its own bounded project budget, never user credits.
create table if not exists public.coco_consult_usage (
  day date not null,
  visitor text not null,
  requests integer not null default 0,
  minute_start timestamptz not null default now(),
  minute_requests integer not null default 0,
  primary key (day, visitor)
);
alter table public.coco_consult_usage enable row level security;
revoke all on public.coco_consult_usage from public, anon, authenticated;
create or replace function public.reserve_coco_consultation(p_visitor text)
returns boolean language plpgsql security definer set search_path = '' as $$
declare
  today date := (now() at time zone 'UTC')::date;
  current_minute timestamptz := date_trunc('minute', now());
  daily_total integer;
  usage_row public.coco_consult_usage%rowtype;
begin
  if p_visitor !~ '^[a-f0-9]{64}$' then return false; end if;
  -- Serialize budget reservations across all edge workers; cap applies before billing.
  perform pg_advisory_xact_lock(612040100);
  delete from public.coco_consult_usage where day < today - 2;
  select coalesce(sum(requests), 0) into daily_total from public.coco_consult_usage where day = today;
  if daily_total >= 400 then return false; end if;
  select * into usage_row from public.coco_consult_usage where day = today and visitor = p_visitor;
  if found and (usage_row.requests >= 40 or (usage_row.minute_start = current_minute and usage_row.minute_requests >= 6)) then return false; end if;
  insert into public.coco_consult_usage (day, visitor, requests, minute_start, minute_requests)
  values (today, p_visitor, 1, current_minute, 1)
  on conflict (day, visitor) do update set
    requests = public.coco_consult_usage.requests + 1,
    minute_requests = case when public.coco_consult_usage.minute_start = current_minute then public.coco_consult_usage.minute_requests + 1 else 1 end,
    minute_start = current_minute;
  return true;
end;
$$;
revoke all on function public.reserve_coco_consultation(text) from public, anon, authenticated;
grant execute on function public.reserve_coco_consultation(text) to service_role;
