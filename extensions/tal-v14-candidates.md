# V14 client14.0.3: candidate arrows

Primary white arrow = Tal's selected move. Smaller numbered arrows2/3 = other ranked policy candidates, not equivalent-strength moves or full variation sequences. Red/blue/green preparation semantics remain unchanged and override alternatives.

The API exposes the top three positive probabilities after the existing tactical guard, from the distribution already computed. No extra inference, search-depth change, candidate selection modification or new weights. Bullet exposes its native guarded policy in the same way. Cache entries retain the metadata. Forced/one-hot mating decisions can have one option only. Local opening-book alternatives use existing recorded frequencies, while retaining the seeded selected main move.

No fabricated arrows are created when candidates are absent. Wrong replies/history/mode invalidate the display. Eleven guide tests and27 API/runtime tests passed locally, including policy-output identity/search-work identity and rejection of illegal/duplicate alternatives. iPhone rendering is unverified.

Install the replacement userscript with older Tal scripts disabled, then reload Safari. Backend API remains on the existing URL, version13.0.2-research. No neural-personality or Elo gain is claimed.
