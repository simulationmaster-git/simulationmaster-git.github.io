// Satellite link budget for Ground-Station.html: one carrier up to a geostationary satellite and down again, with rain.
// Nothing here touches the page, so every function can be tested on its own. The geometry comes from groundstation.js.
// Angles are in degrees, distances and heights in km, frequencies in GHz, rain in mm/h and losses in positive dB.
// p is always a share of an average year, in percent.
//
// Sources:
//   Rain loss: Recommendation ITU-R P.618-14, section 2.2.1.1, with P.838-3 for the loss per kilometre.
//   Rain rate and rain height: coarse copies of the maps in Recommendations ITU-R P.837-7 and P.839-4.
//   DVB-S2 modes: ETSI EN 302 307-1, table 13, for an ideal receiver.
(function (root) {
  'use strict';
  var G = typeof module !== 'undefined' && module.exports ? require('./groundstation.js') : root.GroundStation;
  var RAD = Math.PI / 180, K = 10 * Math.log10(1.380649e-23), WARM = 275;     // dBW/K/Hz, and the temperature of rain in kelvin

  function dB(x) { return 10 * Math.log10(x); }
  function ratio(x) { return Math.pow(10, x / 10); }

  // ---------- maps ----------

  // One letter for each point, row by row from 60 degrees south to 75 degrees north, each row eastwards from 180 degrees west
  var LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_';

  // Rain rate exceeded for 0.01 % of the year, every 2.5 degrees: 3 mm/h x (160 / 3) ^ (letter / 63), and none for A
  var RAIN = [
    'cccbbbbaaZZYYYYYYYZZZaaabbbbbcccccccddddddddcbaZZYXXWWVVVUUUTTTTTTTSSSSSSSSSSSSSTTTUUUUUUUVVVVVVVVVVVUUUUUUVVVVVVVWWWWXXYYYZZZaaaaaZZZaaabbccdcc',
    'ffeeedddcccbaaabbbbccddddddeeeeeffffffffffgggfedcbaaZZYYYXXWWWWWWWWWVVVVVVVVVVVVVVWWXXXXXXXXYYYYYYYYYXXXXXXYYYYYYYYZZZaabbbcccccccbbccccddefffff',
    'ggggfffffffeeeeeeeeefffffffggggggggggggghhijcdeeeeddcbbaabZZYYZZZZZZYYYXXXXXXXXXXYYZZZaaaaaaaaaaabbbbaaZZZaaaabbbbbbbccdddeeeeeeeddeefffffghgggg',
    'hhiihhhhhhhhhhhhhhhhhhhhgghhhhhhhhhhhhhhijnlaeeeeeedddcccccbbbccccbbbbaababaaaaaaaabbcccccccdddddddddcccbcddeeeeddddddeeffgggggggggghhhhhhiihhgg',
    'hiijjjjjjjjjiiiiiiiiiiihhhhiiiiiiiiiiiiijlcSYadeedeefffffffeeeeeeeeeddddeeddddedddddeeefffffffffffffdeeeffgggggggffffgghhhiiiiiiiiiiiiiiijjjihhg',
    'ijkkkkkkkkjjjjjjjjjjjjiijjjjjjjjjjjjijjjjllbVbcddegijjjjjiihhhhhhhhggggggggggggggfgghhhjghhgggghhhgggghhhhiiiiihhhiiiijjjjjjjjjjjjjjjjjjkklmjihh',
    'jkllllllllkkkkkkkkkkkkkkkkkkkkkkkkkkkkkkklomWcdeegiklllkkkkkkjkkkjjjjjiiiiiiihiihiiiijiiiiiiiiijkkkjjkkkjkkkkjjjjkkkkkjjjjkkjjjjjjkkkkkllmnpfiii',
    'lmmmmmmmmmmmmmmmmmmmmmmmmmmmmmmlllllllkkkknkdachihkmnnmmmmmmmmnnmmmmmllkkkjjjjjkkkkkllllllllkllmnnnmmmmmllllkkkkkkkkkjjjjjkkjjjjjkojlmmnnnnpqmjk',
    'nooooooooooooonnoooooooooooooonnnnnmmlllkklneehlmlloppppppppppppoooornmmllkkkklmnnmmnoppppppooooooonnnnmmmmllllkkkkkkkkkkkkkjjjjkkllmoopoooopqmn',
    'pppppppppppppppppqqqqqqqqqppppppooonnmllkjjlXgmoopoqrrrrrrrrrrrqqqqroonnmmlkjkkmnoonopqrrqqqppppoooonnnommmlllkkkkkkkkllkkkkjjjjlkllopqqqqqqppqr',
    'qqqqqrrrrrrrrrrrrrrssrrrrrrrrqqqppoonmljihgkblqrrrqstsssttttssssrrrqpponmlkjihhjklnopqrrqqppqppppppoonnmmmmlllkkkkjjkkmnkkkjjikihiklnrsssrrqqqrq',
    'rrrssssssssssttttttttttttttssrrrqponmlkigeccSlqsttsttutuuuvuuuttsrrqponmkjigedcfehkpqrrrqqqrrrrrqqppoonnmmmmlkkkjjiiikmijihhhhhhhijnntttsssrqrrr',
    'sstttttttuuuuuuuvvvvvvvuuuuttsrqponmljifdaXVDktuuvvuvvuuvwwvvvuttsrponljigebZYXcejmopssrrrstttssrqqpponnnmmlllkjjiiiijnjjiigfhgfijmoqstttssrrrss',
    'uuuuuuvvvvvvvwwwwwwwwwwwvvutsrrponmkjhfdbYUMEbuvwyxwtuuvwxxxwvvttrqonljhfdaXVTOaiopppusrrstvvvuttsrqpppoonmlllkjjiiihhkkkmjimjiijmpqrsttsssssttt',
    'wwwwwwwwwwxxxxxxyyxxywwwvuttrrponlkihfdbZWTLBcqvxyyxu0stwyyxwvutrqonljhfdaXURPhkmoqrpuwsrrxzxwvvutsrqqppoonmmlkkjiihhgkmnnlmnnkjmosstvuttttuuuvv',
    'yxxxxxxxxyyzzzzzzzyyxxwvutsrqonmljihgecaXVTKBPlwxzyyxxw0wyxwvusrpnmkihfecZVRPQXnoqpqqtwttuvzzxwwvutsrrqqpponnmlkkjihhhpsqsttqpnoqsttvvuuuutywwwx',
    'zz0zz0000101111000zyxxvutsqpomlkjihgfecaXUQIHajuyyy0yyxwxyxvtsqonlkihgedbYVSQLmqrqrsrt0wwxwu0yx0wvuuutttsrqpponmmllkklmppuuuuustvvuwwwwwwx1y2yzz',
    '111222222222322010zyxwutrqonmlkjihggfdcaXUMaZdvzxz0zyyxwxxwtrpnlkjihgfecbYWSMipsrstuttwzxyzy4zyyyxxxxwwwvvutssrqqqpppqqstyyxwvvyzyvzyyyzz0000112',
    '444444444433311110zxwusrpnmlkjjihgffecbaZRMdfz2yy0000yxuvyvspnlkjjihgedcbZXTNjtttuuuuxvvy01101000zzzzzzzzyyyxxwwwvuuuuuvxx1xzyx00010011223343444',
    '66666665554432210zxwusrpnmlkjjihhgfeddddXSht420000100zxut1vsqomlkjiihfedcaYVUjuutvvvuuxxx111z11111112222222221110zyyyyyzz00032112123334555555666',
    '7777666655431210zywvtsqponmmlkkjiiihhiifPk00z1010111z0xvtu0vtqpnmlkjihgfecbaemvvvvvuvuvvx101122233333444444444433211111100001223323y157737777777',
    '77666544332100zyxxwvuutsrrrqppppppppqqneaq022322321111yxww0ywutrqpomlkjihhilquxwxxwwuurx20011233444454555555555554444311332023483332887678777777',
    '55433321100zzyyyxxxwwwvvvvvuuuuuuvuuvsnip023433332101001uy010yxwvusrqqpppqtvyyyyyyywuurt1zz01233445555566666666665255446414445453047746777776666',
    '321100zyyyxxxwwwvvvvvuuuuuuttuuuttsrsqnnv1334364322242211232210zyxwvvvvvvxy10y0zy0yysurrvyxxy012344445555556665663465533233335634577687766555444',
    '2100zyyxywvvuutsssssrrqrrrqqqqqrrrqpuporxu2333231312554333322110zyyyyzzz00132zyz00zytxuvrtwvxy01233344455555555543544543224244666777776665544432',
    '444332211000zzyyyxxwwwvvvvvvvvvwwxxxyyxy26x2341001126444444444433222222223343yxzzzzzwyrupttvxy01233344556665555432434513555466666677777776666655',
    '776666665555444443332222221111222344566658x030y1023544444444444434455102z2420xyyzyyxyxsstnpmuxz0233344555566651254344552455666677777788778777777',
    '6666666666666666666665555555555566665675114w000y233333333333333322352zyzzyzzyxxyyyxxwxyssqqjksvxz12333432156655534445665542776777666777766676666',
    '3333333333333333344444555566665555444424530zuxw04322211100000zzzz0410yyyzyyxxxxxxvuuvvwtutqogmpsvxz1234x0345555736325666544776665665555554444333',
    '0zzzzzzzzzzzzzzzzzz00011223333333333231542zxr112210zzyxxwwvvutsrst0zyxxxwwwutsttusrrsrvswgYdahmmqtwy026w02344647y6122566536666655554443322211100',
    'yxxwwwvvuuuuuuuutuuuuuvvwxyzz0012111wy04210z00000zyxwwvutsrpnlngfsuvvusutstrnjqlopoommrsufeYYYafkoswz2zuy134444800201345675555555444332211000zzy',
    'yxxxwvvutssrrqqppoonnnnnoqrtuwzzxp23z122201z10zzzyxwvvusrpnliejXTQmopoonmoqlZKMPOdnkRbfhhkcbedbUahotx1txz02344361133123442444444333322111000zzyy',
    'xxxwwvvutp3rqppnmlkjjihhhijlpuyspy1zzz110zx01110yyxwvutsrpnkgcWROIedgjbafgMXaBQSAHLABALaicSTeSUWTXgou3wy101248wx0y1z10123422232222321110000zyyyx',
    'wwwvvuututtrqponlkjhgfecbbaempxnpyyxwx01z0yw000zyxxwvuusrqomjfaWQNQZZcaXWVaeKCNICAAAAAIXeiUcaYUddVZhtyxz010244yxxz3z022y21100111100000zzzyyyxxxx',
    'wwvvuuttttsrqponmkihfecaZXWdlvnmruxxxyzy00zzzzzyyyxwvvutsrpomjgdZUQUUUUGFFhPBBBBAAAAAAASWgfdZZdbcffnpuwyzzz15521srvxzxyyw12zzzzzzyyzzzyyxxxxxwww',
    'vvvuuttttssrqponmljhfdcaYWXgppolsuwxyyyzzzyyyyyyyxxwwvuutsqpomkifdcXZUVMHGGILBCOBBDAABBSZdZdahfhfaeklpuxz10sms4zlqruwyxyxxy0zyyyxxxxxxxxwwwvvvvv',
    'utttttsssssrrqpomljigecbZZdgqlnnstwxxyyxyzyxxxxxxxxwwvuutsrqpomljifddcbSMPRNOVUbbEHbOMQOTWZcgdYZTRZgsotztdTZadgegowvuwxzxtwy4yyyyxxxxxwwwvvvuuuu',
    'tttttsssssrrqqponmkihfecbeXlllnortuvuuuuwzzyxxxwwwwwvvuuttsrqponlvihjheccbUWZghhhiceeflVYZbhhVWZZWZZnsxdOUVZaabcegqsqtvuvrtvzzxx1xyxxwwwvvvuuutt',
    'tssssssrrrrrqqponmlkigfefYgjghloqttttssttvwxyxxxwwwvvvuuttsrqpponmkkjknjghflijkkkkmjhmmeafhdZXaabbTQXnZGCBIGUUVXbeknqptutrtwvvvvwwxxxwwvvvuuuttt',
    'sssrrrrqqqqqqppoonmljihjhadgffhlortrrrrqpspsvxxxxxwwwvuutssrqpqonmllkkkhikmnnlklnkikgeigggbcrfjccZabdEJPQRJBIMUWadgjnmrsqrsvpqsurstuvuuutttttsss',
    'qqqqqpppppppppoonnmlkjmgZbbfbefloqrrqqppoprnoqsuvvvvuuuutssrqpoonmmllmmjlojklmnmojjkgfgedefheZZZVYYdYYWYZURQRLPSYbcglklsrruqnnopsppqrrrrrrqrrrqq',
    'oooooonnnooononnnmmllkngabbeZcgkmopppnnmmmnokklnopppppssssrrqpoonnmlnkikmnjklnlpmjmkjmkimolhcaYXWVWZhddcaWZWDVWYVXddfgjknpqonmkloomlmnnonnnnnooo',
    'lllllmmmmmmmmmmmmmlllkllddbbdghjklnomkkikkmolllmllllklnpqqqqqpoonnmmmmmlmnlknopnmmlkghklmlkebcaZUWXXZaaddZdddcSQacaccfgiknnpmmkkkmiiiijkkkkkklll',
    'jjjjjkkkkkllllllllllllniYedeghhijklligiijkkkkkjjjlljiikmoppppoooonnmmllkjllmnmnlkkllkjijkihdbcabaYWabcaZcccZUYYXadeefgfhimmnnmnjijgggighhiiiijjj',
    'hhiiiiijjjjjjkkkklllmpihcfdfffghhjjjjiijijjjjjiiiihgghjlmnnnnnnnnnnmlllkkkljjjjlkkkkkjjjiihgeeeedcccdeffegeZUacZcfgggfiiijlmmlljggeeeegffggghhhh',
    'fghiihhhhiiiiijjkklronZeeahgggggiggiiiihcghhhhghhgeefhijjkkkllmmmmmmmkkihjkkjiiiiijjjjjijiiihgghgfefeffefgijfhdcaggeffhhhhjklkhhggdcddefeeeffgfg',
    'eeeffffgfhhhhiijjkmojcdefhihhghggggggfecbefffeeeedcdefghhiijjkllmmmllllkhikkihhjjjiijjjiiiihhhhiihgggfffffgifhfhgfefbeffhhijhfhdcbbbccdcdddgddee',
    'cdddcddeedikhiijkmkfZZaeffhggffeeedaYYYZZabbbcbcabcdeeffgghijjkkllllllliijjlijhfhiiiiiiiihihhhhhhhhhgggggggfgfffeeffdeddefgfdeefhbbbbbbdbccbcccc',
    'bbbaaZadcfeehpnkhZWYbcdfedddcccbaZZXXXXXXYYXXVVXZacdeeeggfgghijjkkkkkjjjjkmehihhfhghhiihhhghhghgfggggghggggffeeddedddededddddcdccddecbbaacbbabbb',
    'ZZZZZaeddedbeZaYbZaZbaZccZaZZYYYYXYXWWWUTUUVWWXWXZabaTNWfffgghhijkjiimhhijkhcdffegggghgffgffffffffgfffffffeeeeddcccccbbcbbbbccddYWYZaaZYZZaaXZaa',
    'XZaZXYZbbcccddcbaaaZXacbXXXXWWWWWWVVVUVTSTVXXWUVVWYZWPJOXdeeeffeaWaeeeefghhhhidefdefefdcdeeeededcdddddddddddcdcabbbaaaaaaaaZaaZYXYXXZZYYXWWYZZYX',
    'WVTUVVYZYYXYYXVXYXXYZZXUVVVRRQRQQRRSTSSRRQSUUQNRSUVVOHDJLMPYabbbbaaabcdeefffgghbcdddedccaaZZaaaZabbcZYZaabbbbaZYYYYYZZZYYaZUVWXWVXXXXXXXXXWUUWWV',
    'QRRSSTTTTSRRQPPQRQQPOPPQRQQPQQQONNQOPRSSRRRPOOQQRSTSOIDBGGHIKMPSYYYZZabccddddeefdbaababaZZYYYXVVUVWVVUWWWYZZYWVVWWWVWXXXXYYXWWWWXXVVUSQRQPPNPRQQ',
    'OPPPPPPPPOONNNNNNNNNNNMOOQPPNJJKOOOOOQRRPOOQPPPQRTPJDBBBBBBBCGKOUVVWWXYYZZaaabbbbbaaaZZYYYYXXVUUUUUUSSSSTTUUVWWWVVUSSTTSRRTURQRRPPPPPPPOOOOOOOOO',
    'OOOOOOOOONNNNNNMMMMMMMMMNJIHFEENJLMMNPONOPOOOPQRTMIECBBBBBBBBBCHLMSTTUUVWWXYYYYXWWWWXXWWVVVVVVVQQSTTTTSSSQQQQQQQRRPOONQPQQQQQQQMMLLLMOOOOONNOOOO'
  ];

  // Height of the 0 degree level above the sea, every 3 degrees, in tenths of a kilometre
  var ZERO = [
    'FFFFFGGGFHIHHHHGGFEEEDEEEDDEEDDDDDEEEEEFFGFGHGGFFGFHHHIMNMOKICGFGIFFDCECBBEGGIIIIIGHGFFDEEEEGGFCCCCCCDDDDDDEEDEFFFFFFEFF',
    'GGGGGHHGGGHHHHFGFFFEEFFFFEEEEEFEFFFFFFFGGGGGFFFFGGHJHGHHGGJJGHGGGIGFDEEEEEFGGHGHGGGFEFFFFEEDDEEDDDDDDDEDEEEEFGGGGGHGGGGG',
    'HHHGHHHHIHHHHHHGGGGGGGGGGGGFGGGGGHHHJMJIIIIHHHHGLJGIHGGHFJHGGHGGFFFGHGGGFGGHHHGHGGGGGGGFFFFFFFFFEEEEEFFFGGGHIHHIIIIIHHHH',
    'JJJJJJKJKJJJJJJIIIIIIIIIIHIIIIJIJJJLQOMLMLLKKKJKJIIIIHHGGGGGGFGGGGGHHIHIIIKKIJIJIIIGHIHHGGGGGGGGGGGGGHHHJJJKLLLLLLLLLKKK',
    'MMLMMMMMLLMLLMLLLLLLKLKKKKKLLLKKLLMMUSOOPOONNMMKKKLKLKJKJKKJIJJJIIJKLKLMMMLMMLMLMMNLMLJKJIIIIIJIIIIJJKLLMNMNOOOQPPPONNON',
    'RPOPOOOOOOOPONNNNNONONNNMNNNONNNONOPTUURTSPQPPONMNNNNMMMMMMMMMNMMMNOOQRSRRRRQQPPPPQPPOONMMMMLLLLLMMMNNOPPPQRRRRSSSSSWUTS',
    'TRRRRQQQQQRRRQRQRPRRRRQPPQRQQRQRQQQRXWZYYZWTTTTSSSRRQQPPPPQQRSRSRQQSUVWXXXXWXWVUUTTTSRRRSRRQPPOOOOPPQQSSUUUVVYWVUVVUVVXV',
    'VVVUUUUTTUUUUVVUUUUUUSSTSTUVVVUUSSTTWcgiffdaYYZYWVWVUUUVVWWWWWWWUUUWXZaaaaaaZYXYYYYYWWWWWVVUUTSSRQRRSTUWWXXWWXYYXXWWXVYZ',
    'XXYXXWXXXWXXXYYXYYYWXXWWXYZZYXZWWVYYcnmlkjhfededcabbZZZZZbaabaZZXYZabdeefffddedeeeddcbbbZaYYXWWVUUTUVWYYZZYbfhjbaaZZYXYY',
    'aabbbaaccacccddedcceddcdccddcbcbbadfcpppoomkkjjiigfgfeeeeffeedcddeflmljjhijijiihgggggedddabbaaZYXYXbeebcdgjhihidddccaaaa',
    'eeeefgghhijjkkkkijjjjiiihhhhggdcbbglittsrqprmnmmlljjjiiijjjjhhjnkmlnopplllllllkkjjkkjkjigeffefeedddgiljiiilkijjiggggeeee',
    'jijllkkmmnnnonmmmlmmmllkkklkkkkfdjkkmztutsrqqopoonnnnnnnmllmklrppoqppqqonononnnnnnnnnmnmklkkjkkgghioooomkllllkljkjlkjjjj',
    'ppppppppqqqqqppoooooonmnmommklmlgmnqmyyuutsrrrqqpppppponnommprqqqsrrrrrrqrrtoppppppqppppoonnpopponnsqqqpooononomooppppop',
    'ttsssssssssssrrqqqqqqqpppqponkqipnrrrv0uuttssssrqqrqqqqpqqtsqpqrrtssstttsttttrrrrssssssssrrqqrrsrposstsrrrrrsrrstttsssst',
    'vuuuuuuuutttttssssssssrsssrrsvwtsttsuzyuttttttsssssssssttrpwurstwtttttutttuutsttuuuuuuutuutttuuutststtttttttuuuuvuuutuuv',
    'wvvvvvvvvuuuuuuuuttuuvvvuuwxrwvuwttw1uvvuttttststttuuuvvuuwwuususutttttttttuvtuuuuvvvvvvvvvvuvvvvvuvvvuuuvvvwvvvvvvvvwww',
    'wwwwwwwwwwvvvvvvvvvwwwwwwxxwwttuvvwuttttttttttstuuvvvwvwvtstutuuttttssttttuuuuvvvvvvvvvvvvvvvvvvwvvwvvwvvvwvwwwvwvwwwwww',
    'wwwwwwwwwwwwvvvwwwwwwwvvwvwwvvvuuvwutttstttttttttuvvvvutvuqutuuutttsstttttuuuuvvvvvvvvvvvvvvuvvvuvvtuvtvvvvvvzvvwwwwwwww',
    'wwwwwwwwwwwwvvwwwwwwwvvvwwvvwvvuvvtttstttttttttttuuuuuuuvuuuuuuuutssssututuuuuvuvvvuuuvvvvvuuvuuvvuvuvvwvvvvtvvwtwwwwwww',
    'wwwwwwwwwwwwwwwwwwwwwwvvwvvvvvvvvvvsssstttttttutuuuuuuuuuuuuuuuuutssssuttuuuuuuuuuuuuuuvuuvuuutuvuvvwvtvuvwvvwvwwvvwwwww',
    'wwwwwwwwwwwwwwwwwwwwwwwwwwwwvvvvvwpssststtttttuuuuuuuuuuuuuuuuuutsssssstuuuuuuuuuuuuuuuuuuuutuuuuvuuuvvwuvuwvvvvvvvwwwww',
    'wwwwwwwwwwwwwwwwwwwwwwwwwvwvwvvvvvutssssttttuuuttuuuuuuuuuutuuuttssssststtttuuuuuuuuuuuuvuuuutuuuuuuuuuvvvvvvvvvvvvvvvww',
    'wwwwwwwvwwwvvvvvvvvwwwvwwvwwvvvvwuuvptrttttttttutttttttttutttttuttsssssstuutuuuvuuuvuuvuvvvuuuvuvuuuvvvvvvwvwvvvvwvvvvww',
    'wwwwwvwvvvvvvvvvvvvvvvvvvvvvvvvvrsstyuuutttuuuuttttttttttstttttsssstssstssstuuvvvvvvvuwvvvvvvuuvvvvwwvvwvwwwwwwwwwwwwwww',
    'wwwwvwwvvvvvvvvuvvuuvvvvvvvvuvvuuuuvutttuttttttttttssssssssssssssttsssssttssuuvvwvvvvvuvwwwwwvvvvvwwwywwwwwwwxxwwwwwwwww',
    'wwwvvvvvvuuuuututuuuuvvvuuvtvussuuututtttttssssssstroqrssssrrrsssstssssstrrsstuwxwwvvwwwxwxwwvvwvwwwxwwwwwwwwwxxwwwwwwww',
    'vvvuuuuuvuttsrstsrsstuuvvurvtuttttttqsqsssrrqqooonnnoppssssrrqrrsttutstssruppqsuxwvvwxxxwxyyyvwwxxxwwvvwwwwwwwwwwwwvvvvv',
    'tttttsrtssqrrpppqpqqruuuvuuttttrrssrsrsrrqqpponlkjjnnpqqsstrrrqrrutssssrrprlmnnnrtuvxyxyyyyyxxvwxxwwvvvvvvvvvvvvvvvuuuuu',
    'tsssrqppqommnlllkmmnoqrsrtuqssrqrrrrrrqqqpooonmljhgjkmnnnosrqrpqtppqpoponnnkolmjloovxzy0zyxwvxwwwwwvutuuuuuutuuuuuuuuttt',
    'pqqpoomlklihhhhihjkloooquusqqrrqqqqqqqpppoonmmmlkhfhfgfheilhimgmlipjnmmlnljjjijpqjwvwzzyzywwuzzyuwuvvsssstssrrrqrsssrrqq',
    'mmllkiihigfdccccdefgiflnuuspoqrqqpoppponnnnmmllkihggdcaZacdfgcgfheWUYcdZihhefgkmajgtvyw2--8656zvuuwvvrrppopomlmmnooommml',
    'fggdceededbaaaZaaaabcddhqrqmnoppopnmlllklllklkjiigfdaZZXYXcehiggaYWSUWXXaedffskfhfmwqs877877831ttutvuspmonjhgeeeeeeefdef',
    'YXYXXZYZaaaYYYXXYZZZaaekmpqmmnnnponjjhgggiiijjihgfecaZXXYYXacZcYaaXVVUVWYcadkkhilgkmu0507972z1upprqqpmiraUobYYYZZWXYXXXX',
    'RSTSRTUVWXXXWWVUVWWVbmhinoomnnmmmllggfecdeeeffffedcaZYWXVWXaZcaaYYWUTXbcdcdkkgfkhhgk1wrttvorw0rqonmmjijhXaRkXTTRSRSSSRRR',
    'OOOOMOPQSTUUTSSSSSTZgdejlkmmmlmgkjjjiddccbbddbbbbaaZYWWVWXccdZZZcYYddcZdZZgjibedWYbcjmrpsroqpsoonmmklkhgggYUUYRRNPQPOOON',
    'KLLLLLLMOOQQPPPQQQSVbdjjijkklljfighghhgfcccddcZXWWWVUTUUUUUWYbcdecdddcZZZbeecZceWbdedhiilmnonmklklmmklhieZWSSRSONKMNNNKK',
    'LJKKKKJKNMNNMNNOOQRTXadgfgiihhifhhfffeebbdcbbbWRSSSSRRRRRTTUWYYbiebbbbaaZZadddccefcfgefhiikmkkjjijjjiihgecZTVVUSOJKJKKKK',
    'IIIJKJJKKKLKKLMNOOYbbfcdeeedeffdgececccbcaYZZWTQPPOOOOOOPQRTVUWabaaaYZYYYZabbabdcccddccddfghgiggigghghggfgfXSUPLPPIHIIJI',
    'HGGHJJJJLLJJKKLLOXZabbcbcccddcbbcXbcbaZaaaYZYWVRPNMMKLLNNPORNPQVWSVVWWXXXYaabbbcddcbbccbbbccccedefgfffgggeaVXTSRTWIJGHHI',
    'HHFHJJKMKKLJIJKMXZbabbbbbccbaaXVWURYYcaaaWUUUTQONLKJIIJJKLMTMLMSPURRTVWWYYYZYZZacbaacbaaZYZaZZaaZefhfffggdbXUUTVVWWNIGFG',
    'FFHHIINNPTTLJaaZaaYYZaabbbaZYTRRPSQXZTVZUSRTPTPLMKHHHHGHHIIIJJSUUUTRRSVVWXXXXZZabbbbbbaZYYYZbbaZbaadccffddadXXZTQQRROLJH',
    'HHHIHJTRUZYYYZYZZbabaYaaaYZaZYUUVSPTRPVaXMJNUbKGGFGGGHIIGHHHHHHUVVUUVVVWVWVWXXXZabccbbbZZYYZaaZYZbbbabddhcdgcdZXZVWTVVWT',
    'YWSPMSUUUWWWWYZXWWUTUUVYZYYYVWXWZXXUSPSZROPNTbYOJGGGHKJJIGGGGFFGJUWVVVWWTUWWXYXXabbZaaaYXZcaZaaaXaaaccdfeeffedZYZZZYYUXc',
    'bYVRLWXZaaaYXXaZYXWVWVUWTTTYURTSVSRQRSLPPLNUSXcfeYXPIFIJHHFFEEFFFFVVWVVXXKKMNQRRYZaZYZaaYZccbabXbZYXXVZaecfcabaMONZYWVXX',
    'aUYXXYYacbbWUTTSWTTQQVTSQSQKNONKILQSRPQLJJPTZceffeXSKJLMHIHGFGEFFFGGGHIIJMPRORaXXXXZZYXWUWVUUURPQSOSTTROQQPPYYaZabUadaab',
    'YXUUVSSVWVVRSTSVUUTRPNOWRJOMGCKFSTMNORNMKORWadddcbZXTJNLMKJIIHGGHILINOOQRSSRSWWYUWXVSSSSORUPQXTWQUMLKMOPPQPAIcXUUZZbaaZa'
  ];

  function sample(map, step, value, lat, lon) {
    var y = Math.max(0, Math.min(map.length - 1, (lat + 60) / step)), x = ((lon + 180) % 360 + 360) % 360 / step, w = map[0].length;
    var i = Math.min(map.length - 2, Math.floor(y)), j = Math.floor(x);
    function at(r, c) { return value(LETTERS.indexOf(map[r].charAt(c % w))); }
    y -= i; x -= j;
    return (1 - y) * ((1 - x) * at(i, j) + x * at(i, j + 1)) + y * ((1 - x) * at(i + 1, j) + x * at(i + 1, j + 1));
  }
  function rainRate(lat, lon) { return sample(RAIN, 2.5, function (c) { return c ? 3 * Math.pow(160 / 3, c / 63) : 0; }, lat, lon); }
  function rainHeight(lat, lon) { return sample(ZERO, 3, function (c) { return c / 10; }, lat, lon) + 0.36; }

  // ---------- rain ----------

  // Loss per kilometre is k x rain ^ a. For circular polarisation both are averages of the vertical and horizontal ones.
  function curve(f, list, m, c) {
    var x = Math.log10(f), sum = m * x + c;
    list.forEach(function (t) { sum += t[0] * Math.exp(-Math.pow((x - t[1]) / t[2], 2)); });
    return sum;
  }
  function specific(f) {
    var kh = Math.pow(10, curve(f, [[-5.3398, -0.10008, 1.13098], [-0.35351, 1.2697, 0.454], [-0.23789, 0.86036, 0.15354], [-0.94158, 0.64552, 0.16817]], -0.18961, 0.71147));
    var kv = Math.pow(10, curve(f, [[-3.80595, 0.56934, 0.81061], [-3.44965, -0.22911, 0.51059], [-0.39902, 0.73042, 0.11899], [0.50167, 1.07319, 0.27195]], -0.16398, 0.63297));
    var ah = curve(f, [[-0.14318, 1.82442, -0.55187], [0.29591, 0.77564, 0.19822], [0.32177, 0.63773, 0.13164], [-5.3761, -0.9623, 1.47828], [16.1721, -3.2998, 3.4399]], 0.67849, -1.95537);
    var av = curve(f, [[-0.07771, 2.3384, -0.76284], [0.56727, 0.95545, 0.54039], [-0.20238, 1.1452, 0.26809], [-48.2991, 0.791669, 0.116226], [48.5833, 0.791459, 0.116479]], -0.053739, 0.83433);
    return { kh: kh, kv: kv, ah: ah, av: av, k: (kh + kv) / 2, a: (kh * ah + kv * av) / (kh + kv) };
  }

  // The rain loss exceeded for p percent of the year, as a function of p from 0.001 to 5.
  // o: lat, el, f, rate (exceeded for 0.01 %), top (height of the rain) and base (height of the station)
  function rainLoss(o) {
    var h = o.top - o.base, s = Math.sin(o.el * RAD), c = Math.cos(o.el * RAD);
    if (!(h > 0) || !(o.rate > 0)) return function () { return 0; };
    var slant = o.el >= 5 ? h / s : 2 * h / (Math.sqrt(s * s + 2 * h / 8500) + s), flat = slant * c;
    var q = o.law || specific(o.f), per = q.k * Math.pow(o.rate, q.a);
    var shrink = 1 / (1 + 0.78 * Math.sqrt(flat * per / o.f) - 0.38 * (1 - Math.exp(-2 * flat)));
    var path = Math.atan2(h, flat * shrink) / RAD > o.el ? flat * shrink / c : h / s;
    var low = Math.max(0, 36 - Math.abs(o.lat));
    var fit = 1 / (1 + Math.sqrt(s) * (31 * (1 - Math.exp(-o.el / (1 + low))) * Math.sqrt(path * per) / (o.f * o.f) - 0.45));
    var top = per * path * fit;                                            // for 0.01 % of the year
    return function (p) {
      var bend = p >= 1 || !low ? 0 : 0.005 * low + (o.el >= 25 ? 0 : 1.8 - 4.25 * s);
      return top * Math.pow(p / 0.01, -(0.655 + 0.033 * Math.log(p) - 0.045 * Math.log(top) - bend * (1 - p) * s));
    };
  }

  // Clear air. Near the horizon the path through it stays finite, because the Earth is round.
  function airLoss(f, el) { var s = Math.sin(el * RAD); return G.airLoss(f, 90) * 2 / (Math.sqrt(s * s + 0.0012) + s); }

  // ---------- the link ----------

  // One end of the link, seen from the satellite's point on the orbit. Rate and base may be left out.
  function end(lat, lon, satLon, rate, base) {
    var v = G.pointing(lat, lon, satLon);
    return { lat: lat, lon: lon, el: v.el, km: v.km, rate: rate || rainRate(lat, lon), top: rainHeight(lat, lon), base: base || 0 };
  }

  // A bent-pipe satellite that works in its linear range, so whatever the uplink loses is missing on the downlink too.
  // o: up and down (two ends), same (true if both are one station, where it rains on both at once), fUp, fDown,
  //    eirpUp and eirpDown (dBW, of this carrier in clear sky), satellite (its G/T), gain (receiving dish, dBi),
  //    temp (receiving noise temperature), rate (symbol rate, Msym/s), other (more losses each way), ci (carrier over
  //    interference) and control (how far the uplink power can rise in rain)
  function budget(o) {
    var band = dB(o.rate * 1e6);
    function leg(e, f, eirp, gt) {
      var path = G.pathLoss(e.km, f), air = airLoss(f, e.el), n0 = eirp - path - air - o.other + gt - K;
      return { f: f, el: e.el, km: e.km, eirp: eirp, path: path, air: air, gt: gt, n0: n0, cn: n0 - band, rate: e.rate, rain: rainLoss({ lat: e.lat, el: e.el, f: f, rate: e.rate, top: e.top, base: e.base }) };
    }
    var up = leg(o.up, o.fUp, o.eirpUp, o.satellite), down = leg(o.down, o.fDown, o.eirpDown, o.gain - dB(o.temp));

    // C/N of the whole link with a dB of rain on the way up and b dB on the way down
    function total(a, b) {
      var lost = Math.max(0, a - o.control), hot = WARM * (1 - ratio(-b));  // rain also radiates noise into the receiver
      return -dB(ratio(lost - up.cn) + ratio(lost + b + dB(1 + hot / o.temp) - down.cn) + ratio(lost - o.ci));
    }
    var clear = total(0, 0);

    // The share of the year below which one kind of rain pushes C/N under a level. Less rain, more C/N, so halving works.
    function when(cn, level) {
      var end = 0.001, lo = Math.log(end), hi = Math.log(5), over = cn(end) - level, slope, mid, i;
      if (over >= 0) {                                                     // rarer than the ITU method covers: go on along its last slope
        slope = (cn(end * 1.1) - cn(end)) / Math.log(1.1);
        return slope > 0 ? end * Math.exp(-over / slope) : 0;
      }
      if (cn(5) < level) return Infinity;
      for (i = 0; i < 40; i++) { mid = (lo + hi) / 2; if (cn(Math.exp(mid)) < level) lo = mid; else hi = mid; }
      return Math.exp(hi);
    }
    function wetUp(p) { return total(up.rain(p), 0); }
    function wetDown(p) { return total(0, down.rain(p)); }
    function wetBoth(p) { return total(up.rain(p), down.rain(p)); }

    // How much of the year C/N is below a level: [rain at the sending end, rain at the receiving end]. At one station the
    // same rain hits both, so there is a single number. Two stations far apart are not wet at the same time.
    function below(level) {
      if (clear < level) return [Infinity];
      return o.same ? [when(wetBoth, level)] : [when(wetUp, level), when(wetDown, level)];
    }
    function sum(list) { return list.reduce(function (a, b) { return a + b; }, 0); }

    // The C/N that the link holds for all but p percent of the year
    function holds(p) {
      if (o.same) return wetBoth(p);
      var lo = -60, hi = clear, mid, i;
      for (i = 0; i < 36; i++) { mid = (lo + hi) / 2; if (sum(below(mid)) <= p) lo = mid; else hi = mid; }
      return lo;
    }

    return {
      up: up, down: down, clear: clear, total: total, below: below, share: function (level) { return sum(below(level)); }, holds: holds,
      noise: { up: ratio(clear - up.cn), down: ratio(clear - down.cn), other: ratio(clear - o.ci) },        // shares of the noise, together 1
      flux: o.eirpUp - up.air - o.other - dB(4 * Math.PI * Math.pow(up.km * 1000, 2)),                       // at the satellite, dBW/m2
      // How far the downlink alone can fall before the whole link reaches a level, for example when the Sun adds noise
      slack: function (level) { var left = ratio(-level) - ratio(-up.cn) - ratio(-o.ci); return left > 0 ? Math.max(0, down.cn + dB(left)) : 0; }
    };
  }

  // DVB-S2 modes: name, bits per symbol, C/N needed in the symbol rate
  var MODES = [
    ['QPSK 1/4', 0.490243, -2.35], ['QPSK 1/3', 0.656448, -1.24], ['QPSK 2/5', 0.789412, -0.3], ['QPSK 1/2', 0.988858, 1], ['QPSK 3/5', 1.188304, 2.23],
    ['QPSK 2/3', 1.322253, 3.1], ['QPSK 3/4', 1.487473, 4.03], ['QPSK 4/5', 1.587196, 4.68], ['QPSK 5/6', 1.654663, 5.18], ['QPSK 8/9', 1.766451, 6.2], ['QPSK 9/10', 1.788612, 6.42],
    ['8-PSK 3/5', 1.779991, 5.5], ['8-PSK 2/3', 1.980636, 6.62], ['8-PSK 3/4', 2.228124, 7.91], ['8-PSK 5/6', 2.478562, 9.35], ['8-PSK 8/9', 2.646012, 10.69], ['8-PSK 9/10', 2.679207, 10.98],
    ['16-APSK 2/3', 2.637201, 8.97], ['16-APSK 3/4', 2.966728, 10.21], ['16-APSK 4/5', 3.165623, 11.03], ['16-APSK 5/6', 3.300184, 11.61], ['16-APSK 8/9', 3.523143, 12.89], ['16-APSK 9/10', 3.567342, 13.13],
    ['32-APSK 3/4', 3.703295, 12.73], ['32-APSK 4/5', 3.951571, 13.64], ['32-APSK 5/6', 4.11954, 14.28], ['32-APSK 8/9', 4.397854, 15.69], ['32-APSK 9/10', 4.453027, 16.05]
  ];
  // The mode that carries most at this C/N, or null if none works
  function best(cn) {
    var top = null;
    MODES.forEach(function (m) { if (m[2] <= cn && (!top || m[1] > top[1])) top = m; });
    return top;
  }

  var api = { rainRate: rainRate, rainHeight: rainHeight, specific: specific, rainLoss: rainLoss, airLoss: airLoss, end: end, budget: budget, MODES: MODES, best: best };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.SatelliteLink = api;
})(typeof window !== 'undefined' ? window : globalThis);
