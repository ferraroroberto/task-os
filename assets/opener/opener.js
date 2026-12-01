/* task-os opener - the launcher Windows runs for a taskos:// URL.
 *
 *     wscript.exe //nologo //E:JScript "opener.js" "%1"
 *
 * Why Windows Script Host: wscript.exe is a windowless program, so no console
 * exists at any point, it starts in a fraction of the time a shell takes, and it
 * receives the URL as an argument that no command interpreter re-parses (a cmd
 * registration runs whatever follows a quote in the URL). It also runs where a
 * policy blocks PowerShell script files. The whole job happens in this process:
 * decode the ref, expand the placeholders from what THIS PC knows, check what may
 * be opened, hand the path to Windows.
 *
 * The rules are opener.cmd's (the list of what opens, what is revealed, what is
 * refused, and opener.env); tests/test_opener.py runs the same table through both.
 * ASCII, ES3 (the JScript engine has no JSON, trim or Array.indexOf).
 *
 *     taskos://selftest            prints TASKOS_OPENER_JS_OK (the installers' probe, under cscript)
 *     TASKOS_OPENER_DRYRUN=1       prints open: / missing: / reveal: / refused: <path> and opens
 *                                  nothing (run it under cscript to capture the line)
 *     TASKOS_OPENER_ENV            overrides the opener.env location
 *
 * Exit codes: 0 opened or revealed, 1 not on this PC, 2 no URL, 3 a quote in the
 * link, 4 unexpected error, 5 resume could not run, 6 refused.
 */
var STARTED = new Date();
var DOCS = '.pdf;.txt;.md;.rtf;.csv;.tsv;.log;.json;.doc;.docx;.xls;.xlsx;.ppt;.pptx;.odt;.ods;.odp;.vsdx;.msg;.eml;.png;.jpg;.jpeg;.gif;.bmp;.webp;.tif;.tiff;.heic;.mp3;.m4a;.wav;.mp4;.mov;.mkv;.webm;.zip';
var LOG_MAX_BYTES = 262144;
var sh = new ActiveXObject('WScript.Shell');
var fso = new ActiveXObject('Scripting.FileSystemObject');
var procEnv = sh.Environment('PROCESS');
var dryRun = procEnv('TASKOS_OPENER_DRYRUN') !== '';

function dataDir() { return procEnv('LOCALAPPDATA') + '\\task-os'; }

/* One info line per link: what happened and how long this process took to hand
 * it to Windows. ASCII (the ref stays percent-encoded), one previous file kept. */
function log(outcome, raw) {
  try {
    var path = dataDir() + '\\opener.log';
    if (fso.FileExists(path) && fso.GetFile(path).Size > LOG_MAX_BYTES) {
      if (fso.FileExists(path + '.1')) fso.DeleteFile(path + '.1');
      fso.MoveFile(path, path + '.1');
    }
    var d = new Date();
    var two = function (n) { return (n < 10 ? '0' : '') + n; };
    var stamp = d.getFullYear() + '-' + two(d.getMonth() + 1) + '-' + two(d.getDate()) + ' ' +
      two(d.getHours()) + ':' + two(d.getMinutes()) + ':' + two(d.getSeconds());
    var file = fso.OpenTextFile(path, 8, true);
    file.WriteLine(stamp + ' INFO launcher ' + outcome + ' ' + (d - STARTED) + ' ms ' +
      encodeURI(raw || '').replace(/%25/g, '%').replace(/[\x00-\x1f]/g, '?'));
    file.Close();
  } catch (e) { /* a log that cannot be written never stops a folder from opening */ }
}

function notice(lines) {
  var body = 'task-os opener\n\n  ' + lines.join('\n  ');
  if (dryRun) WScript.Echo(body);
  else sh.Popup(body, 0, 'task-os opener', 0);
}

function finish(code, outcome, raw) {
  log(outcome, raw);
  WScript.Quit(code);
}

function say(kind, path, raw) {
  WScript.Echo(kind + ': ' + path);
  finish(0, kind, raw);
}

function refuse(path, raw) {
  if (dryRun) say('refused', path, raw);
  log('refused', raw);
  notice(['The opener only opens folders and documents on this PC,', 'and this link points somewhere else:',
    '', '    ' + path, '', 'Nothing was opened.']);
  WScript.Quit(6);
}

function quoteRefused(raw) {
  log('refused-quote', raw);
  notice(['This link carries a quote character, which the app never sends.', 'Nothing was opened.']);
  WScript.Quit(3);
}

function refOf(url) {
  var ref = url;
  if (/^taskos:\/\/open\/?\?ref/i.test(ref)) ref = ref.replace(/^.*?ref=?/i, '');
  else ref = ref.replace(/^taskos:\/\/open\//i, '').replace(/^taskos:(\/\/)?/i, '');
  return ref;
}

function decode(raw) {
  try { return decodeURIComponent(raw); } catch (e) {
    /* a stray "%": decode what is plainly an escaped ASCII character, keep the rest */
    return raw.replace(/%([0-7][0-9a-f])/gi, function (_, hex) { return String.fromCharCode(parseInt(hex, 16)); });
  }
}

function replaceToken(text, token, value) {
  var pattern = new RegExp(token.replace(/[.*+?^${}()|\[\]\\]/g, '\\$&'), 'gi');
  return text.replace(pattern, function () { return value; });
}

/* opener.env is UTF-8 when the app's template or Notepad wrote it, and the PC's
 * own code page when an older install line did: read the first, fall back. */
function readEnvFile(path) {
  if (!fso.FileExists(path) || fso.GetFile(path).Size === 0) return '';
  try {
    var stream = new ActiveXObject('ADODB.Stream');
    stream.Type = 2;
    stream.Charset = 'utf-8';
    stream.Open();
    stream.LoadFromFile(path);
    var text = stream.ReadText();
    stream.Close();
    if (text.indexOf('\ufffd') < 0) return text;
  } catch (e) { /* no ADODB here: the code-page read below */ }
  var file = fso.OpenTextFile(path, 1);
  var plain = file.ReadAll();
  file.Close();
  return plain;
}

function expand(ref, envFile) {
  var lines = readEnvFile(envFile).replace(/^\ufeff/, '').split(/\r?\n/);
  for (var i = 0; i < lines.length; i++) {
    var m = /^\s*([^#=][^=]*?)\s*=(.+)$/.exec(lines[i]);
    if (!m) continue;
    var value = sh.ExpandEnvironmentStrings(m[2]);
    ref = replaceToken(ref, '{sharepoint:' + m[1] + '}', value);
    ref = replaceToken(ref, '{' + m[1] + '}', value);
  }
  var onedrive = procEnv('OneDriveCommercial') || procEnv('OneDrive');
  if (onedrive) ref = replaceToken(ref, '{onedrive}', onedrive);
  if (procEnv('USERNAME')) ref = replaceToken(ref, '{user}', procEnv('USERNAME'));
  ref = ref.replace(/\//g, '\\');
  return /^[a-z]:\\$/i.test(ref) ? ref : ref.replace(/\\+$/, '');
}

/* Reopening a session needs a terminal and a transcript search: opener.ps1's job.
 * The id is matched here, so nothing but a session id reaches that command line. */
function resume(url) {
  var m = /^taskos:\/\/resume\/?\?session=(session_[A-Za-z0-9]+)\/?$/.exec(url);
  var script = fso.GetParentFolderName(WScript.ScriptFullName) + '\\opener.ps1';
  var code = -1;
  if (m && fso.FileExists(script)) {
    var command = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "' + script +
      '" -Url "taskos://resume?session=' + m[1] + '"';
    if (dryRun) { WScript.Echo('resume-launch: ' + m[1]); finish(0, 'resume', url); }
    code = sh.Run(command, 0, true);
  }
  if (code === 0) finish(0, 'resume', url);
  log('resume-failed', url);
  notice(['Resuming a session needs the PowerShell opener, and this PC could not run it.',
    'Open the conversation link instead.']);
  WScript.Quit(5);
}

function openFolder(path) {
  var shell = new ActiveXObject('Shell.Application');
  var withSlash = path.replace(/\\$/, '') + '\\';
  /* The trailing backslash is load-bearing: without it the shell may start a
   * same-named program beside the folder. "opennewwindow" is a folder-only verb
   * and always makes a new window; "open" may only raise one already there. */
  try {
    sh.RegRead('HKCR\\Folder\\shell\\opennewwindow\\command\\DelegateExecute');
    shell.ShellExecute(withSlash, '', '', 'opennewwindow', 1);
  } catch (e) {
    shell.ShellExecute('explorer.exe', '"' + path + '"', '', 'open', 1);
  }
}

function main() {
  var url = WScript.Arguments.length ? WScript.Arguments(0) : '';
  if (url === 'taskos://selftest') { WScript.Echo('TASKOS_OPENER_JS_OK'); WScript.Quit(0); }
  if (/^\s*$/.test(url)) {
    notice(['No URL given. Usage: opener.js "taskos://open?ref=%7Bonedrive%7D%2Ffolder"']);
    WScript.Quit(2);
  }
  /* The registered command passes exactly one quoted argument, so a second one
   * means a quote inside the URL ended the first. Every ref the app builds is
   * percent-encoded: the link was crafted or mangled elsewhere. */
  if (WScript.Arguments.length !== 1 || url.indexOf('"') >= 0) quoteRefused(url);
  if (/^taskos:\/\/resume/i.test(url)) resume(url);

  var raw = refOf(url);
  var ref = decode(raw);
  if (ref.indexOf('"') >= 0) quoteRefused(raw);
  var flipped = ref.replace(/\//g, '\\');
  /* Every ref the app builds starts at a placeholder or a drive letter, so one
   * that names another computer is refused before anything touches it. */
  if (flipped.substr(0, 2) === '\\\\' || /[\x00-\x1f]/.test(ref)) refuse(flipped.replace(/[\x00-\x1f]/g, '?'), raw);

  var envFile = procEnv('TASKOS_OPENER_ENV') || dataDir() + '\\opener.env';
  ref = expand(ref, envFile);
  /* A {sharepoint:<name>} still here has no opener.env line: the missing notice.
   * Otherwise a colon past the drive names a stream and a wildcard names no one file. */
  var unmapped = /\{sharepoint:/i.test(ref);
  if (!unmapped && (/[*?]/.test(ref) || ref.indexOf(':', 2) >= 0)) refuse(ref, raw);

  var isFolder = !unmapped && fso.FolderExists(ref);
  if (isFolder || (!unmapped && fso.FileExists(ref))) {
    /* Windows drops trailing dots and spaces from a name ("x.exe." is x.exe), so
     * the type is read from the name it really opens. */
    var full = fso.GetAbsolutePathName(ref).replace(/[. ]+$/, '');
    if (isFolder) {
      if (dryRun) say('open', ref, raw);
      openFolder(full);
      finish(0, 'open', raw);
    }
    var ext = '.' + fso.GetExtensionName(full).toLowerCase();
    if (ext.length > 1 && (';' + DOCS + ';').indexOf(';' + ext + ';') >= 0) {
      if (dryRun) say('open', ref, raw);
      new ActiveXObject('Shell.Application').ShellExecute(full, '', '', '', 1);
      finish(0, 'open', raw);
    }
    if (dryRun) say('reveal', full, raw);
    new ActiveXObject('Shell.Application').ShellExecute('explorer.exe', '/select,"' + full + '"', '', 'open', 1);
    finish(0, 'reveal', raw);
  }
  if (dryRun) say('missing', ref, raw);
  log('missing', raw);
  notice(['This folder is not synced on this PC, or a placeholder is missing:', '', '    ' + ref, '',
    'Copy the path above (Ctrl+C copies this box), sync the folder here, or add its placeholder to',
    '    ' + envFile, '(one name=path line per placeholder)']);
  WScript.Quit(1);
}

try {
  main();
} catch (e) {
  log('error', '');
  notice(['The opener stopped on an unexpected error:', '    ' + (e.message || e), 'Nothing was opened.']);
  WScript.Quit(4);
}
