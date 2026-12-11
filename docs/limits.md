# Known limits

- A bot account that GitHub types as a user counts as a person unless the TOML file lists it.
- A sync sets the person-or-bot flag of each record when it saves it. A later sync reads only what changed since the
  last one. So after a change to the TOML bot list, older records keep the old flag until a full sync: delete the
  store, and sync again.
- The test flag reads file paths, so a test that lives inside a source file is not seen. It reads at most 100 paths.
- A pull request that still waits can raise a median later, after the period is reported.
- A finding read while a sync runs can see one half-saved page. A pull request that turns into a draft drops out of
  the finding.
- The recount can miss a pull request that changes while it pages through the REST API.
- A sync has no resume. A first sync that fails starts again from the newest page. A rate limit ends a sync with the
  time to try again: the sync does not wait and go on. So a long first sync of a busy repository must finish in one go.
- The data shows what goes together, not what causes what.
- The checker reads numbers and verdicts, not meaning. A placeholder can sit in the wrong sentence, such as a wait
  given as a sample size. A wording check is future work.
- Two runs at once each check the whole-store dollar cap against what was spent before they started.
- The confidence figure is weak. On the held-out runs, it scored worse than a constant forecast.
- The bench has one version, and its held-out set is scored already. A later change scored on the same set gets no
  clean held-out score.
