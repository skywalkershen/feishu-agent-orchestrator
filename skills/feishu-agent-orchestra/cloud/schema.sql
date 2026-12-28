BEGIN;
CREATE TABLE orchestra_mail (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  owner_id text NOT NULL,
  channel text NOT NULL CHECK(channel IN ('mobile','node','presence')),
  payload text NOT NULL,
  reply text,
  claimed boolean NOT NULL DEFAULT false,
  expires timestamptz NOT NULL DEFAULT (now() + interval '25 seconds'),
  _created_at timestamptz(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  _updated_at timestamptz(3) NOT NULL DEFAULT CURRENT_TIMESTAMP,
  _created_by user_profile DEFAULT (CASE WHEN nullif(current_setting('app.user_id',true),'') IS NOT NULL THEN ROW(current_setting('app.user_id',true))::user_profile END),
  _updated_by user_profile DEFAULT (CASE WHEN nullif(current_setting('app.user_id',true),'') IS NOT NULL THEN ROW(current_setting('app.user_id',true))::user_profile END)
);
ALTER TABLE orchestra_mail ENABLE ROW LEVEL SECURITY;
CREATE POLICY service_role_bypass_policy ON orchestra_mail TO service_role USING (true);
CREATE POLICY "修改全部数据" ON orchestra_mail FOR ALL TO authenticated USING (false);
CREATE POLICY "查看全部数据" ON orchestra_mail FOR SELECT TO authenticated USING (false);
CREATE POLICY "修改本人数据" ON orchestra_mail FOR ALL TO authenticated USING (false);
CREATE POLICY orchestra_send ON orchestra_mail FOR INSERT TO authenticated WITH CHECK (
  owner_id='__UID__' AND owner_id=current_setting('app.user_id',true) AND channel='mobile'
  AND NOT claimed AND reply IS NULL AND expires<=now()+interval '26 seconds');
CREATE POLICY orchestra_read ON orchestra_mail FOR SELECT TO authenticated USING (
  owner_id='__UID__' AND owner_id=current_setting('app.user_id',true) AND channel IN ('mobile','presence'));
CREATE POLICY orchestra_consume ON orchestra_mail FOR DELETE TO authenticated USING (
  owner_id='__UID__' AND owner_id=current_setting('app.user_id',true) AND channel='mobile' AND (reply IS NOT NULL OR expires<now()));
CREATE INDEX orchestra_pending ON orchestra_mail (expires) WHERE NOT claimed;
COMMIT;
