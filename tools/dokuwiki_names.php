<?php
/**
 * Reference implementation for the name tests: runs DokuWiki's own cleanID(),
 * cleanUser() and utf8_encodeFN() from a DokuWiki source tree.
 *
 * Usage: php tools/dokuwiki_names.php DOKUWIKI_ROOT < input.json
 * input:  {"conf": {"deaccent": 1, "sepchar": "_", "fnencode": "url"}, "names": ["Zürich Café", ...]}
 * output: [{"id": "...", "user": "...", "fn": "..."}, ...]
 */
$root = rtrim($argv[1], '/');
define('DOKU_INC', $root . '/');
if (!defined('UTF8_MBSTRING')) define('UTF8_MBSTRING', function_exists('mb_strtolower'));
spl_autoload_register(function ($class) use ($root) {
    $prefix = 'dokuwiki\\Utf8\\';
    if (strpos($class, $prefix) === 0) {
        require $root . '/inc/Utf8/' . substr($class, strlen($prefix)) . '.php';
    }
});
require $root . '/inc/pageutils.php';

$input = json_decode(stream_get_contents(STDIN), true);
global $conf;
$conf = array_merge(['deaccent' => 1, 'sepchar' => '_', 'useslash' => 0, 'fnencode' => 'url'], $input['conf']);

$out = [];
foreach ($input['names'] as $name) {
    $GLOBALS['cache_cleanid'] = [];
    $id = cleanID($name);
    $user = cleanID(str_replace([':', '/', ';'], $conf['sepchar'], $name));  // authplain cleanUser()
    $out[] = ['id' => $id, 'user' => $user, 'fn' => utf8_encodeFN(str_replace(':', '/', $id))];
}
echo json_encode($out, JSON_UNESCAPED_UNICODE), "\n";
