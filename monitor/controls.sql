BEGIN;
ALTER TABLE paper_commands ADD COLUMN IF NOT EXISTS operator_name text DEFAULT 'server';
ALTER TABLE paper_commands ADD COLUMN IF NOT EXISTS requested_at timestamptz DEFAULT now();
ALTER TABLE paper_commands ADD COLUMN IF NOT EXISTS acknowledged_at timestamptz;
CREATE OR REPLACE FUNCTION public.paper_ack() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  NEW.acknowledged_at := clock_timestamp();
  RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS paper_ack ON paper_commands;
CREATE TRIGGER paper_ack BEFORE UPDATE OF result ON paper_commands
FOR EACH ROW EXECUTE FUNCTION public.paper_ack();
CREATE OR REPLACE FUNCTION public.request_paper(key_id text, action_name text)
RETURNS text LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
DECLARE old public.paper_commands%ROWTYPE; worker json;
BEGIN
  IF action_name NOT IN ('pause','close','emergency','start') OR key_id IS NULL THEN
    RETURN 'blocked: invalid command';
  END IF;
  SELECT info INTO worker FROM public.paper_worker WHERE id=1 FOR UPDATE;
  SELECT * INTO old FROM public.paper_commands WHERE token=key_id;
  IF FOUND THEN
    IF old.command <> action_name THEN RETURN 'blocked: reused ID'; END IF;
    RETURN coalesce(old.result,'pending');
  END IF;
  IF action_name='start' THEN
    IF coalesce(worker->>'feed_verified','false') <> 'true' THEN RETURN 'blocked: feed validation pending'; END IF;
    IF coalesce(worker->>'mode','') <> 'pause' OR
       coalesce((worker->>'heartbeat')::timestamptz, '-infinity') < now()-interval '15 seconds'
       OR EXISTS (SELECT FROM public.paper_commands WHERE result IS NULL)
       THEN RETURN 'blocked: worker not ready'; END IF;
  ELSE
    UPDATE public.paper_commands SET result='superseded by stop' WHERE command='start' AND result IS NULL;
  END IF;
  INSERT INTO public.paper_commands(token, command, operator_name)
  VALUES(key_id,action_name,coalesce(nullif(current_setting('athena.operator',true),''),'owner'));
  RETURN 'pending';
END $$;
ALTER FUNCTION public.request_paper(text,text) OWNER TO athena;
REVOKE ALL ON FUNCTION public.request_paper(text,text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.request_paper(text,text) TO athena_monitor;
GRANT SELECT ON public.paper_commands TO athena_monitor;
COMMIT;
