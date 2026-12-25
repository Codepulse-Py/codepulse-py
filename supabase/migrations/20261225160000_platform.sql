-- The hosted platform (docs/platform.md): accounts, courses, the students' work, the recording made
-- under consent, what was concluded from it, and the models that conclude it.
--
-- Browsers talk to this database directly, so the rules are here and not in the page:
--   * every table has row level security, and each role gets only the columns it needs;
--   * what must hold together (joining, recording, hints, administration) goes through functions;
--   * detections are written by the server only (functions `gateway_*` and `queue_*`).

create schema private; -- not reachable from outside
grant usage on schema private to authenticated, service_role;
alter default privileges in schema public revoke all on tables from anon, authenticated;
alter default privileges in schema public revoke execute on functions from public, anon, authenticated;
alter default privileges in schema private revoke execute on functions from public;

-- ---------------------------------------------------------------- tables

create table public.profiles (
  id uuid primary key references auth.users on delete cascade,
  full_name text not null check (char_length(full_name) between 1 and 100),
  role text not null default 'student' check (role in ('student', 'instructor', 'admin')),
  wants_instructor boolean not null default false,
  institution text not null default '' check (char_length(institution) <= 150),
  about text not null default '' check (char_length(about) <= 1000),
  created_at timestamptz not null default now()
);

create table public.courses (
  id uuid primary key default gen_random_uuid(),
  owner uuid not null references public.profiles,
  name text not null check (char_length(name) between 1 and 120),
  description text not null default '' check (char_length(description) <= 2000),
  join_code text not null unique
    default upper(substr(replace(gen_random_uuid()::text, '-', ''), 1, 8)),
  archived boolean not null default false,
  created_at timestamptz not null default now()
);
create index on public.courses (owner);

create table public.enrollments (
  course_id uuid references public.courses on delete cascade,
  student_id uuid references public.profiles on delete cascade,
  joined_at timestamptz not null default now(),
  primary key (course_id, student_id)
);
create index on public.enrollments (student_id);

create table public.assignments (
  id uuid primary key default gen_random_uuid(),
  course_id uuid not null references public.courses on delete cascade,
  title text not null check (char_length(title) between 1 and 120),
  instructions text not null default '' check (char_length(instructions) <= 20000),
  starter_code text not null default '' check (char_length(starter_code) <= 50000),
  due_at timestamptz,
  published boolean not null default false,
  created_at timestamptz not null default now()
);
create index on public.assignments (course_id);

-- The student's own copy. Nobody else can read it.
create table public.drafts (
  assignment_id uuid references public.assignments on delete restrict,
  student_id uuid references public.profiles on delete cascade,
  code text not null check (char_length(code) <= 200000),
  updated_at timestamptz not null default now(),
  primary key (assignment_id, student_id)
);
create index on public.drafts (student_id);

-- What the student handed in: the latest version. The instructor can read it.
create table public.submissions (
  assignment_id uuid references public.assignments on delete restrict,
  student_id uuid references public.profiles on delete cascade,
  code text not null check (char_length(code) <= 200000),
  submitted_at timestamptz not null default now(),
  primary key (assignment_id, student_id)
);
create index on public.submissions (student_id);

create table public.consents (
  id bigint generated always as identity primary key,
  student_id uuid not null references public.profiles on delete cascade,
  version text not null,
  accepted_at timestamptz not null default now(),
  withdrawn_at timestamptz
);
create unique index one_consent on public.consents (student_id) where withdrawn_at is null;

create table public.sessions (
  id uuid primary key default gen_random_uuid(),
  student_id uuid not null references public.profiles on delete cascade,
  assignment_id uuid not null references public.assignments on delete restrict,
  consent_id bigint not null references public.consents on delete cascade,
  started_at timestamptz not null default now(),
  last_active_at timestamptz not null default now(),
  ended_at timestamptz,
  last_event_id bigint not null default 0
);
create index on public.sessions (student_id);
create index on public.sessions (assignment_id);
create index on public.sessions (consent_id);

-- One row for each few seconds of work, which takes far less space than one row for each key.
-- The events are those of docs/ingest.md, without `id` (they are consecutive) and `file`.
create table public.event_batches (
  session_id uuid references public.sessions on delete cascade,
  first_id bigint not null,
  last_id bigint not null,
  file text not null,
  events jsonb not null,
  received_at timestamptz not null default now(),
  primary key (session_id, first_id)
);

create table public.models (
  id uuid primary key default gen_random_uuid(),
  name text not null unique check (char_length(name) between 1 and 80),
  kind text not null check (kind in ('rules', 'vllm', 'chat', 'queue')),
  base_url text not null default '',
  model_name text not null default '' check (char_length(model_name) <= 200),
  threshold numeric not null default 0.75 check (threshold between 0 and 1),
  active boolean not null default false,
  secret_id uuid, -- in Supabase Vault
  last_answer_at timestamptz,
  last_error text,
  last_error_at timestamptz,
  created_at timestamptz not null default now(),
  -- Student code goes there: only over HTTPS, or to this computer.
  check (kind not in ('vllm', 'chat') or (model_name <> '' and base_url ~
    '^(https://|http://(localhost|127\.0\.0\.1|host\.docker\.internal)(:\d+)?(/|$))'))
);
create unique index one_active_model on public.models (active) where active;

create table public.model_keys (
  id uuid primary key default gen_random_uuid(),
  model_id uuid not null references public.models on delete cascade,
  name text not null check (char_length(name) between 1 and 80),
  prefix text not null, -- to recognise it; the key itself is not stored
  key_hash text not null unique,
  created_at timestamptz not null default now(),
  last_used_at timestamptz,
  revoked_at timestamptz
);
create index on public.model_keys (model_id);

-- One question about one pattern in one session, and the answer to it.
create table public.detections (
  id bigint generated always as identity primary key,
  session_id uuid not null references public.sessions on delete cascade,
  start_ms bigint not null, -- student's clock, when the pattern appeared
  file text not null,
  detector text not null,
  rule text not null,
  line int not null,
  present boolean not null, -- was the pattern still in the code when it was asked?
  status text not null default 'waiting' check (status in ('waiting', 'answered')),
  prompt jsonb, -- holds student code; deleted when the answer is there
  claimed_at timestamptz,
  attempts int not null default 0,
  label text,
  confidence double precision,
  probs jsonb,
  threshold double precision,
  flagged boolean not null default false,
  question text, -- the model's own, if it wrote one
  model text,
  latency_ms int,
  created_at timestamptz not null default now(),
  answered_at timestamptz,
  unique (session_id, start_ms, file, detector, rule)
);
create index on public.detections (created_at) where status = 'waiting';

create table public.hints (
  id bigint generated always as identity primary key,
  session_id uuid not null references public.sessions on delete cascade,
  detection_id bigint not null references public.detections on delete cascade,
  label text not null,
  level int not null check (level between 1 and 5),
  at_ms bigint not null,
  line int not null,
  content jsonb not null,
  written_by text not null, -- a model's name, or 'template'
  helpful boolean, -- the student's opinion
  created_at timestamptz not null default now(),
  resolved_at timestamptz
);
create unique index one_hint_per_level on public.hints (session_id, label, level)
  where resolved_at is null;
create index on public.hints (detection_id);

insert into public.models (name, kind, threshold, active) values ('Rule checks', 'rules', 0, true);

-- ---------------------------------------------------------------- who may do what

create function private.has_role(role_ text) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (select from public.profiles where id = auth.uid() and role = role_)
$$;

create function private.teaches(course uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select from public.courses c join public.profiles p on p.id = c.owner
    where c.id = course and c.owner = auth.uid() and p.role in ('instructor', 'admin'))
$$;

create function private.enrolled(course uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select from public.enrollments where course_id = course and student_id = auth.uid())
$$;

create function private.course_of(assignment uuid) returns uuid
language sql stable security definer set search_path = '' as $$
  select course_id from public.assignments where id = assignment
$$;

-- A student and the instructor of one of their courses know each other's name.
create function private.knows(person uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select from public.enrollments e join public.courses c on c.id = e.course_id
    where (e.student_id = person and c.owner = auth.uid())
       or (e.student_id = auth.uid() and c.owner = person))
$$;

create function private.can_work(assignment uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select from public.assignments a
    join public.courses c on c.id = a.course_id and not c.archived
    join public.enrollments e on e.course_id = c.id and e.student_id = auth.uid()
    where a.id = assignment and a.published)
$$;

create function private.sees_session(session uuid) returns boolean
language sql stable security definer set search_path = '' as $$
  select exists (
    select from public.sessions s where s.id = session
      and (s.student_id = auth.uid() or private.teaches(private.course_of(s.assignment_id))))
$$;

revoke execute on all functions in schema private from public;
grant execute on all functions in schema private to authenticated;

alter table public.profiles enable row level security;
alter table public.courses enable row level security;
alter table public.enrollments enable row level security;
alter table public.assignments enable row level security;
alter table public.drafts enable row level security;
alter table public.submissions enable row level security;
alter table public.consents enable row level security;
alter table public.sessions enable row level security;
alter table public.event_batches enable row level security;
alter table public.detections enable row level security;
alter table public.hints enable row level security;
alter table public.models enable row level security;
alter table public.model_keys enable row level security;

revoke all on all tables in schema public from anon, authenticated;

grant select on public.profiles to authenticated;
grant update (full_name, institution, about, wants_instructor) on public.profiles to authenticated;
create policy "own profile and people in a common course" on public.profiles for select
  to authenticated using (id = (select auth.uid()) or private.knows(id));
create policy "own profile" on public.profiles for update
  to authenticated using (id = (select auth.uid())) with check (id = (select auth.uid()));

grant select on public.courses to authenticated;
grant insert (name, description), update (name, description, archived)
  on public.courses to authenticated;
alter table public.courses alter column owner set default auth.uid();
create policy "own courses" on public.courses for select to authenticated
  using (owner = (select auth.uid()) or private.enrolled(id));
create policy "instructors open courses" on public.courses for insert to authenticated
  with check (owner = (select auth.uid())
    and ((select private.has_role('instructor')) or (select private.has_role('admin'))));
create policy "the instructor changes the course" on public.courses for update to authenticated
  using (private.teaches(id)) with check (private.teaches(id));

grant select, delete on public.enrollments to authenticated;
create policy "own enrolments and those of own courses" on public.enrollments for select
  to authenticated using (student_id = (select auth.uid()) or private.teaches(course_id));
create policy "leave, or be removed" on public.enrollments for delete
  to authenticated using (student_id = (select auth.uid()) or private.teaches(course_id));

grant select, delete on public.assignments to authenticated;
grant insert (course_id, title, instructions, starter_code, due_at, published),
  update (title, instructions, starter_code, due_at, published)
  on public.assignments to authenticated;
create policy "published ones, or own course" on public.assignments for select to authenticated
  using (private.teaches(course_id) or (published and private.enrolled(course_id)));
create policy "instructor adds" on public.assignments for insert to authenticated
  with check (private.teaches(course_id));
create policy "instructor changes" on public.assignments for update to authenticated
  using (private.teaches(course_id)) with check (private.teaches(course_id));
create policy "instructor deletes" on public.assignments for delete to authenticated
  using (private.teaches(course_id)); -- refused by the foreign keys once somebody worked on it

grant select on public.drafts to authenticated;
grant insert (assignment_id, student_id, code, updated_at),
  update (assignment_id, student_id, code, updated_at) on public.drafts to authenticated;
alter table public.drafts alter column student_id set default auth.uid();
create policy "own drafts" on public.drafts for select to authenticated
  using (student_id = (select auth.uid()));
create policy "new draft" on public.drafts for insert to authenticated
  with check (student_id = (select auth.uid()) and private.can_work(assignment_id));
create policy "save draft" on public.drafts for update to authenticated
  using (student_id = (select auth.uid()))
  with check (student_id = (select auth.uid()) and private.can_work(assignment_id));

grant select on public.submissions to authenticated;
create policy "own work and that of own courses" on public.submissions for select to authenticated
  using (student_id = (select auth.uid()) or private.teaches(private.course_of(assignment_id)));

grant select on public.consents to authenticated;
create policy "own consent" on public.consents for select to authenticated
  using (student_id = (select auth.uid()));

grant select on public.sessions to authenticated;
create policy "own sessions and those of own courses" on public.sessions for select
  to authenticated
  using (student_id = (select auth.uid()) or private.teaches(private.course_of(assignment_id)));

-- Keystrokes: only the student. The instructor sees what was concluded, not the recording.
grant select on public.event_batches to authenticated;
create policy "own recording" on public.event_batches for select to authenticated
  using (exists (select from public.sessions s
                 where s.id = session_id and s.student_id = (select auth.uid())));

grant select (id, session_id, start_ms, file, detector, rule, line, present, status, label,
  confidence, probs, threshold, flagged, model, latency_ms, created_at, answered_at)
  on public.detections to authenticated; -- not the prompt
create policy "of visible sessions" on public.detections for select to authenticated
  using (private.sees_session(session_id));

grant select on public.hints to authenticated;
create policy "of visible sessions" on public.hints for select to authenticated
  using (private.sees_session(session_id));

-- `models` and `model_keys` have no policy: only the administrator's functions read them.

-- ---------------------------------------------------------------- accounts

create function private.new_user() returns trigger
language plpgsql security definer set search_path = '' as $$
begin
  -- The sender chooses this data, so it never decides the role.
  insert into public.profiles (id, full_name, wants_instructor) values (
    new.id,
    coalesce(nullif(left(trim(new.raw_user_meta_data ->> 'full_name'), 100), ''), 'New user'),
    coalesce(new.raw_user_meta_data ->> 'wants_instructor', '') = 'true');
  return new;
end $$;
create trigger new_user after insert on auth.users
  for each row execute function private.new_user();

-- ---------------------------------------------------------------- students

create function public.join_course(p_code text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare course public.courses;
begin
  select * into course from public.courses
    where join_code = upper(regexp_replace(p_code, '[^A-Za-z0-9]', '', 'g')) and not archived;
  if course.id is null then raise exception 'no_such_course'; end if;
  if course.owner = auth.uid() then raise exception 'own_course'; end if;
  insert into public.enrollments (course_id, student_id) values (course.id, auth.uid())
    on conflict do nothing;
  return course.id;
end $$;

create function public.submit_work(p_assignment uuid, p_code text) returns timestamptz
language plpgsql security definer set search_path = '' as $$
begin
  if not private.can_work(p_assignment) then raise exception 'not_open'; end if;
  insert into public.submissions (assignment_id, student_id, code)
    values (p_assignment, auth.uid(), p_code)
    on conflict (assignment_id, student_id)
    do update set code = excluded.code, submitted_at = now();
  return now();
end $$;

-- Change it together with the text in frontend/platform/src/Consent.tsx.
create function private.consent_version() returns text
language sql immutable set search_path = '' as $$ select 'platform-2026-12a' $$;

create function public.give_consent(p_version text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  if p_version is distinct from private.consent_version() then
    raise exception 'old_consent_text';
  end if;
  update public.consents set withdrawn_at = now()
    where student_id = auth.uid() and withdrawn_at is null and version <> p_version;
  insert into public.consents (student_id, version) values (auth.uid(), p_version)
    on conflict (student_id) where withdrawn_at is null do nothing;
end $$;

-- Deletes everything that was recorded and concluded. The student's own work stays.
create function public.withdraw_consent() returns int
language plpgsql security definer set search_path = '' as $$
declare n int;
begin
  update public.consents set withdrawn_at = now()
    where student_id = auth.uid() and withdrawn_at is null;
  delete from public.sessions where student_id = auth.uid();
  get diagnostics n = row_count;
  return n;
end $$;

create function public.start_session(p_assignment uuid) returns uuid
language plpgsql security definer set search_path = '' as $$
declare consent bigint; id_ uuid;
begin
  if not private.can_work(p_assignment) then raise exception 'not_open'; end if;
  select id into consent from public.consents
    where student_id = auth.uid() and withdrawn_at is null
      and version = private.consent_version()
    for share; -- a withdrawal waits, and then deletes this session too
  if consent is null then raise exception 'no_consent'; end if;
  insert into public.sessions (student_id, assignment_id, consent_id)
    values (auth.uid(), p_assignment, consent) returning id into id_;
  return id_;
end $$;

-- The session if it is the caller's and still open; locked until the transaction is over.
create function private.open_session(p_session uuid, p_student uuid) returns public.sessions
language plpgsql security definer set search_path = '' as $$
declare s public.sessions;
begin
  select * into s from public.sessions where id = p_session and student_id = p_student for update;
  -- After a withdrawal the session does not exist any more.
  if s.id is null then raise exception 'unauthorized'; end if;
  if s.ended_at is not null then raise exception 'session_ended'; end if;
  return s;
end $$;

-- Store a batch exactly once and without holes, as backend/app/ingest.py does.
create function public.store_events(p_session uuid, p_first bigint, p_file text, p_events jsonb)
returns jsonb
language plpgsql security definer set search_path = '' as $$
declare s public.sessions; n int; known int;
begin
  s := private.open_session(p_session, auth.uid());
  if jsonb_typeof(p_events) is distinct from 'array' then raise exception 'invalid'; end if;
  n := jsonb_array_length(p_events);
  if p_first is null or p_first < 1 or n not between 1 and 500 or p_first + n > 500000
    or char_length(coalesce(p_file, '')) not between 1 and 255
    or octet_length(p_events::text) > 1000000
    or exists (select from jsonb_array_elements(p_events) e where
      jsonb_typeof(e) <> 'object' or jsonb_typeof(e -> 't') is distinct from 'number'
      or coalesce(e ->> 'kind', '') not in ('edit', 'key', 'cursor', 'run_start', 'run_end'))
  then raise exception 'invalid'; end if;
  if p_first > s.last_event_id + 1 then
    return jsonb_build_object('ok', false, 'error', 'gap', 'expected', s.last_event_id + 1);
  end if;
  known := s.last_event_id + 1 - p_first; -- sent before, but the answer got lost
  if known < n then
    insert into public.event_batches (session_id, first_id, last_id, file, events)
      select p_session, s.last_event_id + 1, p_first + n - 1, p_file, jsonb_agg(e order by i)
      from jsonb_array_elements(p_events) with ordinality as x (e, i) where i > known;
    update public.sessions set last_event_id = p_first + n - 1, last_active_at = now()
      where id = p_session;
  end if;
  return jsonb_build_object('ok', true, 'stored', greatest(n - known, 0),
    'last_id', greatest(s.last_event_id, p_first + n - 1));
end $$;

create function public.end_session(p_session uuid) returns void
language sql security definer set search_path = '' as $$
  update public.sessions set ended_at = now()
    where id = p_session and student_id = auth.uid() and ended_at is null
$$;

-- The student's open hints: what the next level is worked out from (docs/interventions.md).
create function public.open_hints() returns table (id bigint, session_id uuid, label text,
  level int, at_ms bigint)
language sql stable security definer set search_path = '' as $$
  select h.id, h.session_id, h.label, h.level, h.at_ms
  from public.hints h join public.sessions s on s.id = h.session_id
  where s.student_id = auth.uid() and h.resolved_at is null
$$;

create function public.give_hint(p_session uuid, p_detection bigint, p_at_ms bigint, p_line int,
  p_content jsonb, p_by_model boolean) returns bigint
language plpgsql security definer set search_path = '' as $$
declare d public.detections; next int; id_ bigint;
begin
  perform private.open_session(p_session, auth.uid());
  select * into d from public.detections
    where id = p_detection and session_id = p_session and flagged;
  if d.id is null or jsonb_typeof(p_content) is distinct from 'object'
    or octet_length(p_content::text) > 20000 then raise exception 'invalid'; end if;
  select coalesce(max(o.level), 0) + 1 into next from public.open_hints() o where o.label = d.label;
  if next > 5 then return null; end if;
  insert into public.hints (session_id, detection_id, label, level, at_ms, line, content, written_by)
    values (p_session, d.id, d.label, next, p_at_ms, p_line, p_content,
      case when p_by_model and next = 1 and d.question is not null then d.model else 'template' end)
    on conflict do nothing returning id into id_;
  return id_;
end $$;

create function public.resolve_hints(p_labels text[]) returns void
language sql security definer set search_path = '' as $$
  update public.hints set resolved_at = now()
    where label = any (p_labels) and id in (select o.id from public.open_hints() o)
$$;

create function public.rate_hint(p_hint bigint, p_helpful boolean) returns void
language sql security definer set search_path = '' as $$
  update public.hints h set helpful = p_helpful from public.sessions s
    where h.id = p_hint and s.id = h.session_id and s.student_id = auth.uid()
$$;

-- ---------------------------------------------------------------- progress and dashboard

-- One line for each misconception of a student. For the student: from all courses. For an
-- instructor: from this instructor's courses only.
create function public.student_progress(p_student uuid) returns table (label text,
  detections bigint, sessions bigint, last_seen timestamptz, level int, hints bigint,
  since timestamptz)
language sql stable security definer set search_path = '' as $$
  with seen as (
    select s.id from public.sessions s where s.student_id = p_student
      and (p_student = auth.uid() or private.teaches(private.course_of(s.assignment_id)))
  ), helped as (
    select h.label, count(*) n, max(h.level) filter (where h.resolved_at is null) level,
      min(h.created_at) filter (where h.resolved_at is null) since
    from public.hints h where h.session_id in (select id from seen) group by h.label
  )
  select d.label, count(*), count(distinct d.session_id), max(d.created_at),
    coalesce(max(h.level), 0), coalesce(max(h.n), 0), max(h.since)
  from public.detections d left join helped h on h.label = d.label
  where d.flagged and d.session_id in (select id from seen)
  group by d.label order by max(d.created_at) desc
$$;

-- The rule for "may need help" of docs/dashboard.md, also in backend/app/dashboard.py.
create function private.at_risk(levels int[]) returns boolean
language sql immutable set search_path = '' as $$
  select coalesce(array_length(levels, 1), 0) >= 2
    or coalesce((select max(l) from unnest(levels) l), 0) >= 3
$$;

create function public.course_dashboard(p_course uuid) returns jsonb
language plpgsql stable security definer set search_path = '' as $$
declare result jsonb;
begin
  if not private.teaches(p_course) then raise exception 'unauthorized'; end if;
  with work as ( -- opening the editor and leaving is not taking part
    select s.id, s.student_id, s.assignment_id, s.last_active_at
    from public.sessions s join public.assignments a on a.id = s.assignment_id
    where a.course_id = p_course and s.last_event_id > 0
  ), found as (
    select w.student_id, w.assignment_id, d.label, d.model
    from public.detections d join work w on w.id = d.session_id where d.flagged
  ), ladders as (
    select w.student_id, h.label, max(h.level) level, min(h.created_at) since
    from public.hints h join work w on w.id = h.session_id
    where h.resolved_at is null group by w.student_id, h.label
  ), risk as (
    select l.student_id, jsonb_agg(jsonb_build_object('label', l.label, 'level', l.level,
        'since', l.since) order by l.level desc, l.label) open, max(l.level) top, count(*) n
    from ladders l group by l.student_id having private.at_risk(array_agg(l.level))
  )
  select jsonb_build_object(
    'enrolled', (select count(*) from public.enrollments where course_id = p_course),
    'students', (select count(distinct student_id) from work),
    'submissions', (select count(*) from public.submissions u
      join public.assignments a on a.id = u.assignment_id where a.course_id = p_course),
    'assignments', (select coalesce(jsonb_agg(jsonb_build_object('name', a.id, 'title', a.title,
        'students', (select count(distinct w.student_id) from work w where w.assignment_id = a.id))
        order by a.created_at, a.id), '[]')
      from public.assignments a where a.course_id = p_course and a.published),
    'cells', (select coalesce(jsonb_agg(c), '[]') from (
      select null::uuid assignment, label, count(distinct student_id) students from found
        group by label
      union all
      select assignment_id, label, count(distinct student_id) from found
        group by assignment_id, label) c),
    'at_risk', (select coalesce(jsonb_agg(jsonb_build_object('id', r.student_id,
        'participant', p.full_name, 'open', r.open, 'last_active',
        (select max(w.last_active_at) from work w where w.student_id = r.student_id))
        order by r.top desc, r.n desc, p.full_name), '[]')
      from risk r join public.profiles p on p.id = r.student_id),
    'models', (select coalesce(jsonb_agg(distinct model), '[]') from found)
  ) into result;
  return result;
end $$;

create function public.course_students(p_course uuid) returns table (id uuid, full_name text,
  joined_at timestamptz, last_active timestamptz, submissions bigint, open bigint, at_risk boolean)
language plpgsql stable security definer set search_path = '' as $$
begin
  if not private.teaches(p_course) then raise exception 'unauthorized'; end if;
  return query
  select p.id, p.full_name, e.joined_at,
    (select max(s.last_active_at) from public.sessions s
      join public.assignments a on a.id = s.assignment_id
      where s.student_id = p.id and a.course_id = p_course),
    (select count(*) from public.submissions u join public.assignments a on a.id = u.assignment_id
      where u.student_id = p.id and a.course_id = p_course),
    count(l.level), private.at_risk(array_agg(l.level) filter (where l.level is not null))
  from public.enrollments e
  join public.profiles p on p.id = e.student_id
  left join lateral (
    select max(h.level) as level from public.hints h
    join public.sessions s on s.id = h.session_id
    join public.assignments a on a.id = s.assignment_id
    where s.student_id = p.id and a.course_id = p_course and h.resolved_at is null
    group by h.label) l on true
  where e.course_id = p_course
  group by p.id, p.full_name, e.joined_at
  order by p.full_name;
end $$;

-- ---------------------------------------------------------------- administration

create function private.admin_only() returns void
language plpgsql stable security definer set search_path = '' as $$
begin
  if not private.has_role('admin') then raise exception 'unauthorized'; end if;
end $$;

create function public.admin_people() returns table (id uuid, full_name text, email text,
  role text, wants_instructor boolean, institution text, created_at timestamptz)
language plpgsql stable security definer set search_path = '' as $$
begin
  perform private.admin_only();
  return query select p.id, p.full_name, u.email::text, p.role, p.wants_instructor, p.institution,
    p.created_at from public.profiles p join auth.users u on u.id = p.id
    order by (p.wants_instructor and p.role = 'student') desc, p.created_at desc limit 1000;
end $$;

create function public.admin_set_role(p_person uuid, p_role text) returns void
language plpgsql security definer set search_path = '' as $$
begin
  perform private.admin_only();
  -- So that there is always an administrator.
  if p_person = auth.uid() then raise exception 'own_role'; end if;
  update public.profiles set role = p_role, wants_instructor = false where id = p_person;
end $$;

create function public.admin_models() returns jsonb
language plpgsql stable security definer set search_path = '' as $$
begin
  perform private.admin_only();
  return jsonb_build_object(
    'waiting', (select count(*) from public.detections where status = 'waiting'),
    'oldest_waiting', (select min(created_at) from public.detections where status = 'waiting'),
    'answered_24h', (select count(*) from public.detections
      where answered_at > now() - interval '24 hours'),
    'latency_ms', (select percentile_cont(0.95) within group (order by latency_ms)
      from public.detections where answered_at > now() - interval '24 hours'),
    'models', (select jsonb_agg(to_jsonb(m) - 'secret_id' || jsonb_build_object(
        'has_secret', m.secret_id is not null,
        'answers', (select count(*) from public.detections d where d.model = m.name),
        'keys', (select coalesce(jsonb_agg(to_jsonb(k) - 'key_hash' order by k.created_at), '[]')
          from public.model_keys k where k.model_id = m.id and k.revoked_at is null))
        order by m.created_at) from public.models m));
end $$;

-- `p_secret`: null keeps the stored one, '' removes it.
create function public.admin_save_model(p_id uuid, p_name text, p_kind text, p_base_url text,
  p_model_name text, p_threshold numeric, p_secret text) returns uuid
language plpgsql security definer set search_path = '' as $$
declare m public.models; id_ uuid := coalesce(p_id, gen_random_uuid());
begin
  perform private.admin_only();
  select * into m from public.models where id = p_id;
  if p_id is not null and m.id is null then raise exception 'not_found'; end if;
  insert into public.models (id, name, kind, base_url, model_name, threshold)
    values (id_, trim(p_name), p_kind, trim(p_base_url), trim(p_model_name), p_threshold)
    on conflict (id) do update set name = excluded.name, kind = excluded.kind,
      base_url = excluded.base_url, model_name = excluded.model_name,
      threshold = excluded.threshold;
  if p_secret is not null or m.base_url is distinct from trim(p_base_url) then
    -- A new address never gets the key of the old one.
    if m.secret_id is not null then delete from vault.secrets where id = m.secret_id; end if;
    update public.models set secret_id = case when coalesce(p_secret, '') <> ''
      then vault.create_secret(p_secret, 'model-' || gen_random_uuid()) end where id = id_;
  end if;
  return id_;
end $$;

create function public.admin_activate_model(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  perform private.admin_only();
  if not exists (select from public.models where id = p_id) then
    raise exception 'not_found';
  end if;
  update public.models set active = false where active;
  update public.models set active = true, last_error = null, last_error_at = null where id = p_id;
end $$;

create function public.admin_delete_model(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
declare m public.models;
begin
  perform private.admin_only();
  select * into m from public.models where id = p_id;
  if m.active or m.kind = 'rules' then raise exception 'in_use'; end if;
  if m.secret_id is not null then delete from vault.secrets where id = m.secret_id; end if;
  delete from public.models where id = p_id;
end $$;

-- The only moment at which the key can be read.
create function public.admin_create_key(p_model uuid, p_name text) returns text
language plpgsql security definer set search_path = '' as $$
declare key text := 'cpk_' || encode(extensions.gen_random_bytes(24), 'hex');
begin
  perform private.admin_only();
  if not exists (select from public.models where id = p_model and kind = 'queue') then
    raise exception 'not_found';
  end if;
  insert into public.model_keys (model_id, name, prefix, key_hash) values (p_model, trim(p_name),
    left(key, 10), encode(extensions.digest(key, 'sha256'), 'hex'));
  return key;
end $$;

create function public.admin_revoke_key(p_id uuid) returns void
language plpgsql security definer set search_path = '' as $$
begin
  perform private.admin_only();
  update public.model_keys set revoked_at = now() where id = p_id;
end $$;

-- ---------------------------------------------------------------- the model gateway (server only)

create function public.gateway_open(p_student uuid, p_session uuid, p_candidates jsonb)
returns jsonb
language plpgsql security definer set search_path = '' as $$
declare m public.models; waiting jsonb;
begin
  perform private.open_session(p_session, p_student);
  select * into m from public.models where active;
  if m.id is null then raise exception 'no_model'; end if;
  if jsonb_typeof(p_candidates) is distinct from 'array' or jsonb_array_length(p_candidates) > 20
    or (select count(*) from public.detections where session_id = p_session) > 500
  then raise exception 'invalid'; end if;
  insert into public.detections (session_id, start_ms, file, detector, rule, line, present, prompt)
    select p_session, c.start_ms, c.file, c.detector, c.rule, c.line, c.present, c.prompt
    from jsonb_to_recordset(p_candidates) as c (start_ms bigint, file text, detector text,
      rule text, line int, present boolean, prompt jsonb)
    on conflict do nothing;
  -- The indentation rule needs no model (docs/finetune_v2.md); its answer comes with the question.
  perform private.record_answer(d.id, 'indentation-rule', 0, c.probs, null, 0)
    from jsonb_to_recordset(p_candidates) as c (start_ms bigint, file text, detector text,
      rule text, probs jsonb)
    join public.detections d on d.session_id = p_session and d.start_ms = c.start_ms
      and d.file = c.file and d.detector = c.detector and d.rule = c.rule and d.status = 'waiting'
    where c.detector = 'indentation_scope' and c.probs is not null;
  if m.kind = 'queue' then
    waiting := '[]';
  else -- also those that were asked before without an answer
    with mine as (
      update public.detections set claimed_at = now(), attempts = attempts + 1
      where id in (select id from public.detections
        where session_id = p_session and status = 'waiting' and attempts < 20
          and (claimed_at is null or claimed_at < now() - interval '60 seconds')
        order by id limit 20)
      returning id, detector, prompt)
    select coalesce(jsonb_agg(to_jsonb(mine)), '[]') into waiting from mine;
  end if;
  return jsonb_build_object('waiting', waiting, 'model', to_jsonb(m) - 'secret_id' ||
    jsonb_build_object('secret',
      (select decrypted_secret from vault.decrypted_secrets where id = m.secret_id)));
end $$;

create function private.record_answer(p_detection bigint, p_model text, p_threshold numeric,
  p_probs jsonb, p_question text, p_latency_ms int) returns public.detections
language plpgsql security definer set search_path = '' as $$
declare labels constant text[] := array['mutable_default', 'aliasing', 'identity_literal',
    'indentation_scope', 'global_local', 'self_confusion', 'int_division', 'NONE'];
  top text; p double precision; total double precision; d public.detections;
begin
  if jsonb_typeof(p_probs) is distinct from 'object' or exists (
    select from jsonb_each(p_probs) where key <> all (labels) or jsonb_typeof(value) <> 'number'
      or value::text::numeric not between 0 and 1) then raise exception 'invalid'; end if;
  select sum(value::text::double precision) into total from jsonb_each(p_probs);
  if total is null or abs(total - 1) > 0.02 then raise exception 'invalid'; end if;
  select key, value::text::double precision into top, p from jsonb_each(p_probs)
    order by value::text::numeric desc, key limit 1;
  update public.detections set status = 'answered', prompt = null, label = top, confidence = p,
      probs = p_probs, threshold = p_threshold, flagged = top <> 'NONE' and p >= p_threshold,
      question = left(p_question, 1000), model = p_model, latency_ms = p_latency_ms,
      answered_at = now()
    where id = p_detection and status = 'waiting' returning * into d;
  return d; -- null: somebody was faster, or the student withdrew
end $$;

-- For "Test connection" on the administrator's page.
create function public.gateway_model(p_person uuid, p_model uuid) returns jsonb
language sql stable security definer set search_path = '' as $$
  select to_jsonb(m) - 'secret_id' || jsonb_build_object('secret',
    (select decrypted_secret from vault.decrypted_secrets where id = m.secret_id))
  from public.models m where m.id = p_model
    and exists (select from public.profiles where id = p_person and role = 'admin')
$$;

create function public.gateway_answer(p_detection bigint, p_model uuid, p_probs jsonb,
  p_question text, p_latency_ms int) returns void
language plpgsql security definer set search_path = '' as $$
declare m public.models;
begin
  update public.models set last_answer_at = now() where id = p_model returning * into m;
  if m.id is null then raise exception 'no_model'; end if;
  perform private.record_answer(p_detection, m.name, m.threshold, p_probs, p_question, p_latency_ms);
end $$;

create function public.gateway_failed(p_detection bigint, p_model uuid, p_error text) returns void
language sql security definer set search_path = '' as $$
  update public.models set last_error = left(p_error, 200), last_error_at = now()
    where id = p_model;
$$; -- it is asked again after 60 seconds

create function public.gateway_detections(p_session uuid) returns jsonb
language sql stable security definer set search_path = '' as $$
  select coalesce(jsonb_agg(to_jsonb(d) - 'prompt' - 'probs' order by d.id), '[]')
  from public.detections d where d.session_id = p_session
$$;

-- For a model that collects its questions (kind `queue`).
create function private.queue_auth(p_key_hash text) returns public.models
language plpgsql security definer set search_path = '' as $$
declare m public.models;
begin
  select o.* into m from public.model_keys k join public.models o on o.id = k.model_id
    where k.key_hash = p_key_hash and k.revoked_at is null and o.kind = 'queue';
  if m.id is null then raise exception 'unauthorized'; end if;
  update public.model_keys set last_used_at = now() where key_hash = p_key_hash;
  return m;
end $$;

create function public.queue_model(p_key_hash text) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare m public.models := private.queue_auth(p_key_hash);
begin
  return jsonb_build_object('name', m.name, 'active', m.active, 'threshold', m.threshold,
    'waiting', case when m.active
      then (select count(*) from public.detections where status = 'waiting') else 0 end);
end $$;

create function public.queue_claim(p_key_hash text, p_limit int) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare m public.models := private.queue_auth(p_key_hash); jobs jsonb;
begin
  if not m.active then return '[]'; end if;
  with taken as (
    update public.detections set claimed_at = now(), attempts = attempts + 1
    where id in (select id from public.detections
      where status = 'waiting' and attempts < 20
        and (claimed_at is null or claimed_at < now() - interval '120 seconds')
      order by id limit least(greatest(coalesce(p_limit, 8), 1), 32) for update skip locked)
    returning id, detector, prompt, created_at)
  select coalesce(jsonb_agg(jsonb_build_object('id', id, 'detector', detector,
    'messages', prompt -> 'classify', 'question_messages', prompt -> 'question',
    'created_at', created_at) order by id), '[]') into jobs from taken;
  return jobs;
end $$;

create function public.queue_answer(p_key_hash text, p_detection bigint, p_probs jsonb,
  p_question text, p_latency_ms int) returns jsonb
language plpgsql security definer set search_path = '' as $$
declare m public.models := private.queue_auth(p_key_hash); d public.detections;
begin
  if not m.active then raise exception 'not_active'; end if;
  d := private.record_answer(p_detection, m.name, m.threshold, p_probs, p_question, p_latency_ms);
  update public.models set last_answer_at = now() where id = m.id;
  return jsonb_build_object('stored', d.id is not null, 'label', d.label,
    'confidence', d.confidence, 'flagged', d.flagged);
end $$;

-- ---------------------------------------------------------------- who may call what

revoke execute on all functions in schema public from public, anon, authenticated;
revoke execute on all functions in schema private from public, anon;
revoke execute on function private.open_session, private.record_answer, private.queue_auth,
  private.new_user, private.admin_only from authenticated;
grant execute on function public.join_course, public.submit_work, public.give_consent,
  public.withdraw_consent, public.start_session, public.store_events, public.end_session,
  public.open_hints, public.give_hint, public.resolve_hints, public.rate_hint,
  public.student_progress, public.course_dashboard, public.course_students, public.admin_people,
  public.admin_set_role, public.admin_models, public.admin_save_model, public.admin_activate_model,
  public.admin_delete_model, public.admin_create_key, public.admin_revoke_key to authenticated;
grant execute on function public.gateway_open, public.gateway_model, public.gateway_answer, public.gateway_failed,
  public.gateway_detections, public.queue_model, public.queue_claim, public.queue_answer
  to service_role;
