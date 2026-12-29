# Audio feeds

Any audio file placed in one of the show folders becomes an episode in that
show's podcast feed.

| Show | Folder | Feed address |
| --- | --- | --- |
| Today I Will | `episodes/today-i-will/` | `https://jpitkin.github.io/Test/today-i-will.xml` |
| Revised for Clarity | `episodes/revised-for-clarity/` | `https://jpitkin.github.io/Test/revised-for-clarity.xml` |
| Custom Books | `episodes/custom-books/` | `https://jpitkin.github.io/Test/custom-books.xml` |

- Add an episode: upload a file to the show's folder (web upload or `git push`).
  The feeds rebuild automatically in a minute or two.
- Add the text of an episode (optional): put files with the same name next to
  the audio file. `Name.html` becomes the episode's description, and `Name.srt`
  its timed transcript.
- Move an episode to another show: move the file, and any text files with its
  name, to that show's folder.
- Remove an episode: delete the file.

A file placed directly in `episodes/`, or with the same name as one in another
show, stops the build, and the published feeds stay as they were.

Do not rename a file after it has been published: the episode ID is based on
the filename, so a rename makes it look like a new episode and loses its
playback position.

Every published episode opens with a soft bell, so a listener hears where a new
one starts. The build adds it, along with the matching shift in the transcript
times. Upload recordings and transcripts without it. The bell is in `sounds/`,
one file for each MP3 format in use; an episode in another format is published
without it, and the build log says so.

The audio is served from a Cloudflare R2 bucket, `podcast-audio`, at
`https://audio.revisedforclarity.com/episodes/`. Each build copies new and
changed audio there and checks every address before the feeds are published. It
needs three repository secrets: `R2_ENDPOINT`, `R2_ACCESS_KEY_ID` and
`R2_SECRET_ACCESS_KEY`. Deleting an episode here does not delete its audio from
the bucket.

The repository and the published files are public. GitHub Pages, which serves
the feeds and transcripts, allows 1 GB in total.
