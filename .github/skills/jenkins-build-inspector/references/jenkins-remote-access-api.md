# Jenkins Remote Access API

Use this reference when inspecting a build on a self-hosted Jenkins controller.

## Core rule

Prefer Jenkins API JSON endpoints over UI scraping. Keep requests read-only and scoped to the requested build.

## What to fetch

- Build metadata: `.../<job>/<build>/api/json`
- Console output: `.../<job>/<build>/consoleText`
- Pipeline stage detail, when available: `.../<job>/<build>/wfapi/describe`
- Test results: `.../<job>/<build>/testReport/api/json`
- Artifacts: build JSON includes artifact metadata; download from `.../<job>/<build>/artifact/<relativePath>`

## Useful build fields

Request only the fields needed for the response. A compact tree often covers most use cases:

`url,fullDisplayName,displayName,number,building,result,timestamp,duration,queueId,estimatedDuration,actions[parameters[name,value]],culprits[fullName],artifacts[fileName,relativePath],builtOn`

Add `changeSet[*]` only when changelog context matters.

## Output shape

Return the build identity first, then:

1. Current status and duration
2. Trigger/cause and parameters
3. Stage or pipeline summary, if available
4. Console highlights or failure lines
5. Test summary and failing tests
6. Artifact names and download paths
7. Any missing data or plugin limits

## Security boundaries

- Never print tokens, cookies, or credentials.
- Prefer the Keychain-backed wrapper or an existing Jenkins auth context.
- Treat internal controller URLs as sensitive; do not rewrite or expose them beyond what the user supplied.
- If TLS verification is needed for a self-signed controller, use the user's approved trust store or CA file.

## Secure local wrapper

Use the local wrapper in `scripts/jenkins_build_data.py` so the token stays in Keychain:

```bash
python3 scripts/jenkins_build_data.py store-token --host jenkins.example.com --user alice
python3 scripts/jenkins_build_data.py fetch \
  --user alice \
  https://jenkins.example.com/job/example-job/lastBuild \
  --include metadata,stages,tests,console,artifacts
```

The wrapper reads the token from the macOS Keychain at runtime and never accepts it on the command line.

## If the build is still running

Poll the build JSON until `building` becomes false, then re-read the final result and any completed test/artifact data.

## If Pipeline data is unavailable

Fall back to build JSON plus `consoleText` and test report data. Do not guess stage boundaries.
