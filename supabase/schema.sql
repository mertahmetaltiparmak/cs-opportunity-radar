-- CS Opportunity Radar - Supabase (PostgreSQL + pgvector) Schema
-- Run this inside Supabase SQL Editor before enabling SUPABASE_URL / SUPABASE_SERVICE_KEY.

create extension if not exists vector;

create table if not exists public.seen_urls (
    url_hash text primary key,
    canonical_url text not null,
    source_name text not null,
    status text not null check (status in ('valid', 'rejected', 'expired', 'duplicate', 'dead_link', 'error')),
    checked_at timestamptz not null default now()
);

create table if not exists public.opportunities (
    id bigserial primary key,
    title text not null,
    organizer text not null,
    category text not null check (
        category in (
            'hackathon',
            'competition',
            'bootcamp_training',
            'internship_program',
            'fellowship_workshop'
        )
    ),
    deadline date,
    event_date date,
    location_type text not null check (location_type in ('online', 'onsite', 'hybrid')),
    city text,
    tech_tags text[] not null default '{}',
    summary text not null,
    prize_or_benefit text,
    primary_url text not null,
    source_urls text[] not null default '{}',
    embedding vector(768),
    is_archived boolean not null default false,
    created_at timestamptz not null default now(),
    updated_at timestamptz not null default now(),
    unique (primary_url, title)
);

create index if not exists idx_opportunities_deadline
    on public.opportunities (is_archived, deadline asc);

create index if not exists idx_opportunities_embedding_hnsw
    on public.opportunities
    using hnsw (embedding vector_cosine_ops);

-- Vector similarity search RPC for hybrid deduplication
create or replace function public.match_opportunities(
    query_embedding vector(768),
    match_threshold float default 0.78,
    match_count int default 5
)
returns table (
    id bigint,
    title text,
    organizer text,
    category text,
    deadline date,
    primary_url text,
    source_urls text[],
    similarity float
)
language sql stable
as $$
    select
        o.id,
        o.title,
        o.organizer,
        o.category,
        o.deadline,
        o.primary_url,
        o.source_urls,
        1 - (o.embedding <=> query_embedding) as similarity
    from public.opportunities o
    where o.is_archived = false
      and o.embedding is not null
      and 1 - (o.embedding <=> query_embedding) >= match_threshold
    order by o.embedding <=> query_embedding
    limit match_count;
$$;

-- Allow public read-only access for a Vercel / Next.js frontend using the anon key
alter table public.opportunities enable row level security;
create policy "Public read active opportunities"
    on public.opportunities
    for select
    using (is_archived = false);
