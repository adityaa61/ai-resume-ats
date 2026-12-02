-- Prepared for review. This script has NOT been executed.
-- Run in your Supabase project's SQL editor when ready.
-- The backend uses its secret key; user-facing access is restricted by RLS.

begin;

create table if not exists public.analyses (
    id uuid primary key default gen_random_uuid(),
    user_id uuid not null references auth.users(id) on delete cascade,
    filename text not null,
    ats_score numeric not null default 0 check (ats_score between 0 and 100),
    keyword_match numeric not null default 0 check (keyword_match between 0 and 100),
    missing_keywords jsonb not null default '[]'::jsonb,
    created_at timestamptz not null default now(),
    analysis_result jsonb not null default '{}'::jsonb
);

create index if not exists analyses_user_created_idx
    on public.analyses (user_id, created_at desc);

alter table public.analyses enable row level security;

grant select, insert, update, delete on public.analyses to service_role;
revoke all on public.analyses from anon;
revoke all on public.analyses from authenticated;
grant select on public.analyses to authenticated;

-- Make this policy idempotent without replacing an existing policy.
do $$
begin
    if not exists (
        select 1 from pg_policies
        where schemaname = 'public'
          and tablename = 'analyses'
          and policyname = 'Users can read their own analyses'
    ) then
        create policy "Users can read their own analyses"
            on public.analyses for select to authenticated
            using ((select auth.uid()) = user_id);
    end if;
end
$$;

commit;
