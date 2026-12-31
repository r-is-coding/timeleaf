/* Timeleaf: the day or night edition, and the colour of the paper, by the real sky where the
   reader is (docs/DESIGN.md, "The sky"). The only script on the site. It starts from the paper's own
   city, <html data-lat data-lon data-tz>; if the device is set to another time zone, it takes that
   zone's main city instead and writes its name on the page. Then it works out where the sun is right now, sets data-theme, and mixes a share of
   the colour of a clear sky at that sun height into the paper. Weather plays no part (owner,
   2026-12-17). It stores nothing and asks no site anything.
   Without it the page is on neutral paper and follows the device's light or dark setting. */
(function (root) {
  "use strict";
  var RAD = Math.PI / 180;
  /* Sunrise and sunset are when the sun's centre is 0.833 degrees below the horizon:
     its own radius plus the bending of light in the air. */
  var HORIZON = -0.833;

  /* The sun's elevation in degrees above the horizon at (lat, lon) at an instant given in
     milliseconds since 1970 UTC. The Astronomical Almanac's low-precision formulas: good to about
     0.01 degrees of the sun's position between 1950 and 2050, far finer than a colour needs. */
  function sunElevation(lat, lon, ms) {
    var d = ms / 86400000 - 10957.5; /* days since 2000-01-01 12:00 UTC */
    var g = (357.529 + 0.98560028 * d) * RAD; /* mean anomaly */
    var q = 280.459 + 0.98564736 * d; /* mean longitude */
    var l = (q + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * RAD; /* ecliptic longitude */
    var e = (23.439 - 0.00000036 * d) * RAD; /* tilt of the Earth's axis */
    var ra = Math.atan2(Math.cos(e) * Math.sin(l), Math.cos(l)); /* right ascension */
    var dec = Math.asin(Math.sin(e) * Math.sin(l)); /* declination */
    var gmst = 18.697374558 + 24.06570982441908 * d; /* Greenwich sidereal time, hours */
    var h = (gmst * 15 + lon) * RAD - ra; /* local hour angle */
    var f = lat * RAD;
    return Math.asin(Math.sin(f) * Math.sin(dec) + Math.cos(f) * Math.cos(dec) * Math.cos(h)) / RAD;
  }

  function edition(lat, lon, ms) {
    return sunElevation(lat, lon, ms) < HORIZON ? "dark" : "light";
  }

  /* The colour of a clear sky by the sun's height in degrees: night, the blue hour, the rose and
     peach of sunrise and sunset, the pale low sun, the full blue of a high one. */
  var CLEAR = [
    [-18, [9, 13, 28]], [-12, [14, 20, 44]], [-6, [32, 42, 82]], [-3, [78, 74, 120]], [-0.8, [176, 140, 160]],
    [1.5, [226, 184, 160]], [4, [186, 206, 228]], [10, [140, 184, 228]], [30, [98, 158, 224]], [60, [80, 146, 222]]
  ];
  /* The two editions' own colours, as in style.css, and the share of sky their paper takes. */
  var EDITIONS = {
    light: { paper: [238, 238, 234], ink: [23, 20, 15], accent: [185, 45, 20], share: 0.2 },
    dark: { paper: [18, 21, 28], ink: [236, 229, 213], accent: [255, 138, 107], share: 0.32 }
  };

  function mix(a, b, k) {
    return [a[0] + (b[0] - a[0]) * k, a[1] + (b[1] - a[1]) * k, a[2] + (b[2] - a[2]) * k];
  }
  function clearSky(elev) {
    var i;
    if (elev <= CLEAR[0][0]) return CLEAR[0][1];
    for (i = 1; i < CLEAR.length; i++) {
      if (elev <= CLEAR[i][0]) {
        return mix(CLEAR[i - 1][1], CLEAR[i][1], (elev - CLEAR[i - 1][0]) / (CLEAR[i][0] - CLEAR[i - 1][0]));
      }
    }
    return CLEAR[CLEAR.length - 1][1];
  }

  /* The colour of the sky, [r, g, b], for the sun's elevation: always a clear sky. */
  function skyColour(elev) {
    return clearSky(elev);
  }

  function luminance(c) {
    function f(v) {
      v /= 255;
      return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
    }
    return 0.2126 * f(c[0]) + 0.7152 * f(c[1]) + 0.0722 * f(c[2]);
  }
  function contrast(a, b) {
    var x = luminance(a), y = luminance(b);
    return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05);
  }
  function hex(c) {
    var i, s = "#";
    for (i = 0; i < 3; i++) s += ("0" + Math.round(c[i]).toString(16)).slice(-2);
    return s;
  }

  /* Everything the page wears for one sky. The paper takes the edition's share of the sky's colour,
     less wherever that would bring the text under 7.5 to 1 or the accent under 4.6 to 1 (WCAG asks
     7 and 4.5). The muted ink is then the lightest one that still reads at 7.1 to 1. */
  function palette(elev) {
    var theme = elev < HORIZON ? "dark" : "light";
    var ed = EDITIONS[theme], sky = skyColour(elev);
    var share = ed.share, paper, wash, muted, t, w, i;
    for (i = 0; i < 24; i++) {
      paper = mix(ed.paper, sky, share);
      if (contrast(ed.ink, paper) >= 7.5 && contrast(ed.accent, paper) >= 4.6) break;
      share *= 0.85;
    }
    for (t = 0.32; t >= 0; t -= 0.02) {
      muted = mix(ed.ink, paper, t);
      if (contrast(muted, paper) >= 7.1) break;
    }
    /* Form fields and preformatted text sit on a wash: the paper, a little toward the ink, but
       never so far that the accent or the muted ink would be hard to read on it. */
    for (w = 0.06; w > 0; w -= 0.01) {
      wash = mix(paper, ed.ink, w);
      if (contrast(ed.accent, wash) >= 4.55 && contrast(muted, wash) >= 4.55) break;
    }
    if (!(w > 0)) wash = paper;
    return {
      theme: theme,
      sky: hex(sky),
      paper: hex(paper),
      wash: hex(wash),
      muted: hex(muted),
      rule: hex(mix(paper, ed.ink, 0.17))
    };
  }

  if (typeof module === "object" && module.exports) {
    module.exports = {
      sunElevation: sunElevation, edition: edition, HORIZON: HORIZON,
      skyColour: skyColour, palette: palette, cityOf: cityOf, contrast: contrast, EDITIONS: EDITIONS
    };
  }
  /* The main city of every time zone and where it is, in whole degrees: "zone lat lon;", and older names
     as "old>new;". */
  /* ZONES:begin (written by scripts/places.py, from the IANA time zone database) */
  var ZONES = ";" +
    "Africa/Abidjan 5 -4;Africa/Accra 6 0;Africa/Addis_Ababa 9 39;Africa/Algiers 37 3;Africa/Asmara 15 39;Africa/Bamako 13 -8;Africa/Bangui 4 19;Africa/Banjul 13 -17;Africa/Bissau 12 -16;Africa/Blantyre -16 35;Africa/Brazzaville -4 15;Africa/Bujumbura -3 29;Africa/Cairo 30 31;Africa/Casablanca 34 -8;Africa/Ceuta 36 -5;Africa/Conakry 10 -14;Africa/Dakar 15 -17;Africa/Dar_es_Salaam -7 39;Africa/Djibouti 12 43;Africa/Douala 4 10;Africa/El_Aaiun 27 -13;Africa/Freetown 8 -13;Africa/Gaborone -25 26;Africa/Harare -18 31;Africa/Johannesburg -26 28;Africa/Juba 5 32;Africa/Kampala 0 32;Africa/Khartoum 16 33;Africa/Kigali -2 30;Africa/Kinshasa -4 15;Africa/Lagos 6 3;Africa/Libreville 0 9;Africa/Lome 6 1;Africa/Luanda -9 13;Africa/Lubumbashi -12 27;Africa/Lusaka -15 28;Africa/Malabo 4 9;Africa/Maputo -26 33;Africa/Maseru -29 28;Africa/Mbabane -26 31;Africa/Mogadishu 2 45;Africa/Monrovia 6 -11;Africa/Nairobi -1 37;Africa/Ndjamena 12 15;Africa/Niamey 14 2;Africa/Nouakchott 18 -16;Africa/Ouagadougou 12 -2;Africa/Porto-Novo 6 3;Africa/Sao_Tome 0 7;Africa/Tripoli 33 13;Africa/Tunis 37 10;Africa/Windhoek -23 17;America/Adak 52 -177;America/Anchorage 61 -150;America/Anguilla 18 -63;America/Antigua 17 -62;America/Araguaina -7 -48;America/Argentina/Buenos_Aires -35 -58;America/Argentina/Catamarca -28 -66;America/Argentina/Cordoba -31 -64;America/Argentina/Jujuy -24 -65;America/Argentina/La_Rioja -29 -67;America/Argentina/Mendoza -33 -69;America/Argentina/Rio_Gallegos -52 -69;America/Argentina/Salta -25 -65;America/Argentina/San_Juan -32 -69;America/Argentina/San_Luis -33 -66;America/Argentina/Tucuman -27 -65;America/Argentina/Ushuaia -55 -68;America/Aruba 12 -70;America/Asuncion -25 -58;America/Atikokan 49 -92;America/Bahia -13 -39;America/Bahia_Banderas 21 -105;America/Barbados 13 -60;America/Belem -1 -48;America/Belize 18 -88;America/Blanc-Sablon 51 -57;America/Boa_Vista 3 -61;America/Bogota 5 -74;America/Boise 44 -116;America/Cambridge_Bay 69 -105;America/Campo_Grande -20 -55;" +
    "America/Cancun 21 -87;America/Caracas 10 -67;America/Cayenne 5 -52;America/Cayman 19 -81;America/Chicago 42 -88;America/Chihuahua 29 -106;America/Ciudad_Juarez 32 -106;America/Costa_Rica 10 -84;America/Coyhaique -46 -72;America/Creston 49 -117;America/Cuiaba -16 -56;America/Curacao 12 -69;America/Danmarkshavn 77 -19;America/Dawson 64 -139;America/Dawson_Creek 56 -120;America/Denver 40 -105;America/Detroit 42 -83;America/Dominica 15 -61;America/Edmonton 54 -113;America/Eirunepe -7 -70;America/El_Salvador 14 -89;America/Fort_Nelson 59 -123;America/Fortaleza -4 -38;America/Glace_Bay 46 -60;America/Goose_Bay 53 -60;America/Grand_Turk 21 -71;America/Grenada 12 -62;America/Guadeloupe 16 -62;America/Guatemala 15 -91;America/Guayaquil -2 -80;America/Guyana 7 -58;America/Halifax 45 -64;America/Havana 23 -82;America/Hermosillo 29 -111;America/Indiana/Indianapolis 40 -86;America/Indiana/Knox 41 -87;America/Indiana/Marengo 38 -86;America/Indiana/Petersburg 38 -87;America/Indiana/Tell_City 38 -87;America/Indiana/Vevay 39 -85;America/Indiana/Vincennes 39 -88;America/Indiana/Winamac 41 -87;America/Inuvik 68 -134;America/Iqaluit 64 -68;America/Jamaica 18 -77;America/Juneau 58 -134;America/Kentucky/Louisville 38 -86;America/Kentucky/Monticello 37 -85;America/Kralendijk 12 -68;America/La_Paz -16 -68;America/Lima -12 -77;America/Los_Angeles 34 -118;America/Lower_Princes 18 -63;America/Maceio -10 -36;America/Managua 12 -86;America/Manaus -3 -60;America/Marigot 18 -63;America/Martinique 15 -61;America/Matamoros 26 -98;America/Mazatlan 23 -106;America/Menominee 45 -88;America/Merida 21 -90;America/Metlakatla 55 -132;America/Mexico_City 19 -99;America/Miquelon 47 -56;America/Moncton 46 -65;America/Monterrey 26 -100;America/Montevideo -35 -56;America/Montserrat 17 -62;America/Nassau 25 -77;America/New_York 41 -74;America/Nome 65 -165;America/Noronha -4 -32;America/North_Dakota/Beulah 47 -102;America/North_Dakota/Center 47 -101;America/North_Dakota/New_Salem 47 -101;America/Nuuk 64 -52;" +
    "America/Ojinaga 30 -104;America/Panama 9 -80;America/Paramaribo 6 -55;America/Phoenix 33 -112;America/Port-au-Prince 19 -72;America/Port_of_Spain 11 -62;America/Porto_Velho -9 -64;America/Puerto_Rico 18 -66;America/Punta_Arenas -53 -71;America/Rankin_Inlet 63 -92;America/Recife -8 -35;America/Regina 50 -105;America/Resolute 75 -95;America/Rio_Branco -10 -68;America/Santarem -2 -55;America/Santiago -33 -71;America/Santo_Domingo 18 -70;America/Sao_Paulo -24 -47;America/Scoresbysund 70 -22;America/Sitka 57 -135;America/St_Barthelemy 18 -63;America/St_Johns 48 -53;America/St_Kitts 17 -63;America/St_Lucia 14 -61;America/St_Thomas 18 -65;America/St_Vincent 13 -61;America/Swift_Current 50 -108;America/Tegucigalpa 14 -87;America/Thule 77 -69;America/Tijuana 33 -117;America/Toronto 44 -79;America/Tortola 18 -65;America/Vancouver 49 -123;America/Whitehorse 61 -135;America/Winnipeg 50 -97;America/Yakutat 60 -140;Antarctica/Casey -66 111;Antarctica/Davis -69 78;Antarctica/DumontDUrville -67 140;Antarctica/Macquarie -54 159;Antarctica/Mawson -68 63;Antarctica/McMurdo -78 167;Antarctica/Palmer -65 -64;Antarctica/Rothera -68 -68;Antarctica/Syowa -69 40;Antarctica/Troll -72 3;Antarctica/Vostok -78 107;Arctic/Longyearbyen 78 16;Asia/Aden 13 45;Asia/Almaty 43 77;Asia/Amman 32 36;Asia/Anadyr 65 177;Asia/Aqtau 45 50;Asia/Aqtobe 50 57;Asia/Ashgabat 38 58;Asia/Atyrau 47 52;Asia/Baghdad 33 44;Asia/Bahrain 26 51;Asia/Baku 40 50;Asia/Bangkok 14 101;Asia/Barnaul 53 84;Asia/Beirut 34 36;Asia/Bishkek 43 75;Asia/Brunei 5 115;Asia/Chita 52 113;Asia/Colombo 7 80;Asia/Damascus 34 36;Asia/Dhaka 24 90;Asia/Dili -9 126;Asia/Dubai 25 55;Asia/Dushanbe 39 69;Asia/Famagusta 35 34;Asia/Gaza 32 34;Asia/Hebron 32 35;Asia/Ho_Chi_Minh 11 107;Asia/Hong_Kong 22 114;Asia/Hovd 48 92;Asia/Irkutsk 52 104;Asia/Jakarta -6 107;Asia/Jayapura -3 141;Asia/Jerusalem 32 35;Asia/Kabul 35 69;Asia/Kamchatka 53 159;Asia/Karachi 25 67;Asia/Kathmandu 28 85;Asia/Khandyga 63 136;Asia/Kolkata 23 88;Asia/Krasnoyarsk 56 93;" +
    "Asia/Kuala_Lumpur 3 102;Asia/Kuching 2 110;Asia/Kuwait 29 48;Asia/Macau 22 114;Asia/Magadan 60 151;Asia/Makassar -5 119;Asia/Manila 15 121;Asia/Muscat 24 59;Asia/Nicosia 35 33;Asia/Novokuznetsk 54 87;Asia/Novosibirsk 55 83;Asia/Omsk 55 73;Asia/Oral 51 51;Asia/Phnom_Penh 12 105;Asia/Pontianak 0 109;Asia/Pyongyang 39 126;Asia/Qatar 25 52;Asia/Qostanay 53 64;Asia/Qyzylorda 45 65;Asia/Riyadh 25 47;Asia/Sakhalin 47 143;Asia/Samarkand 40 67;Asia/Seoul 38 127;Asia/Shanghai 31 121;Asia/Singapore 1 104;Asia/Srednekolymsk 67 154;Asia/Taipei 25 122;Asia/Tashkent 41 69;Asia/Tbilisi 42 45;Asia/Tehran 36 51;Asia/Thimphu 27 90;Asia/Tokyo 36 140;Asia/Tomsk 56 85;Asia/Ulaanbaatar 48 107;Asia/Urumqi 44 88;Asia/Ust-Nera 65 143;Asia/Vientiane 18 103;Asia/Vladivostok 43 132;Asia/Yakutsk 62 130;Asia/Yangon 17 96;Asia/Yekaterinburg 57 61;Asia/Yerevan 40 44;Atlantic/Azores 38 -26;Atlantic/Bermuda 32 -65;Atlantic/Canary 28 -15;Atlantic/Cape_Verde 15 -24;Atlantic/Faroe 62 -7;Atlantic/Madeira 33 -17;Atlantic/Reykjavik 64 -22;Atlantic/South_Georgia -54 -37;Atlantic/St_Helena -16 -6;Atlantic/Stanley -52 -58;Australia/Adelaide -35 139;Australia/Brisbane -27 153;Australia/Broken_Hill -32 141;Australia/Darwin -12 131;Australia/Eucla -32 129;Australia/Hobart -43 147;Australia/Lindeman -20 149;Australia/Lord_Howe -32 159;Australia/Melbourne -38 145;Australia/Perth -32 116;Australia/Sydney -34 151;Europe/Amsterdam 52 5;Europe/Andorra 42 2;Europe/Astrakhan 46 48;Europe/Athens 38 24;Europe/Belgrade 45 20;Europe/Berlin 52 13;Europe/Bratislava 48 17;Europe/Brussels 51 4;Europe/Bucharest 44 26;Europe/Budapest 48 19;Europe/Busingen 48 9;Europe/Chisinau 47 29;Europe/Copenhagen 56 13;Europe/Dublin 53 -6;Europe/Gibraltar 36 -5;Europe/Guernsey 49 -3;Europe/Helsinki 60 25;Europe/Isle_of_Man 54 -4;Europe/Istanbul 41 29;Europe/Jersey 49 -2;Europe/Kaliningrad 55 20;Europe/Kirov 59 50;Europe/Kyiv 50 31;Europe/Lisbon 39 -9;Europe/Ljubljana 46 15;Europe/London 52 0;Europe/Luxembourg 50 6;Europe/Madrid 40 -4;" +
    "Europe/Malta 36 15;Europe/Mariehamn 60 20;Europe/Minsk 54 28;Europe/Monaco 44 7;Europe/Moscow 56 38;Europe/Oslo 60 11;Europe/Paris 49 2;Europe/Podgorica 42 19;Europe/Prague 50 14;Europe/Riga 57 24;Europe/Rome 42 12;Europe/Samara 53 50;Europe/San_Marino 44 12;Europe/Sarajevo 44 18;Europe/Saratov 52 46;Europe/Simferopol 45 34;Europe/Skopje 42 21;Europe/Sofia 43 23;Europe/Stockholm 59 18;Europe/Tallinn 59 25;Europe/Tirane 41 20;Europe/Ulyanovsk 54 48;Europe/Vaduz 47 10;Europe/Vatican 42 12;Europe/Vienna 48 16;Europe/Vilnius 55 25;Europe/Volgograd 49 44;Europe/Warsaw 52 21;Europe/Zagreb 46 16;Europe/Zurich 47 9;Indian/Antananarivo -19 48;Indian/Chagos -7 72;Indian/Christmas -10 106;Indian/Cocos -12 97;Indian/Comoro -12 43;Indian/Kerguelen -49 70;Indian/Mahe -5 55;Indian/Maldives 4 74;Indian/Mauritius -20 58;Indian/Mayotte -13 45;Indian/Reunion -21 55;Pacific/Apia -14 -172;Pacific/Auckland -37 175;Pacific/Bougainville -6 156;Pacific/Chatham -44 -177;Pacific/Chuuk 7 152;Pacific/Easter -27 -109;Pacific/Efate -18 168;Pacific/Fakaofo -9 -171;Pacific/Fiji -18 178;Pacific/Funafuti -9 179;Pacific/Galapagos -1 -90;Pacific/Gambier -23 -135;Pacific/Guadalcanal -10 160;Pacific/Guam 13 145;Pacific/Honolulu 21 -158;Pacific/Kanton -3 -172;Pacific/Kiritimati 2 -157;Pacific/Kosrae 5 163;Pacific/Kwajalein 9 167;Pacific/Majuro 7 171;Pacific/Marquesas -9 -140;Pacific/Midway 28 -177;Pacific/Nauru -1 167;Pacific/Niue -19 -170;Pacific/Norfolk -29 168;Pacific/Noumea -22 166;Pacific/Pago_Pago -14 -171;Pacific/Palau 7 134;Pacific/Pitcairn -25 -130;Pacific/Pohnpei 7 158;Pacific/Port_Moresby -10 147;Pacific/Rarotonga -21 -160;Pacific/Saipan 15 146;Pacific/Tahiti -18 -150;Pacific/Tarawa 1 173;Pacific/Tongatapu -21 -175;Pacific/Wake 19 167;Pacific/Wallis -13 -176;America/Buenos_Aires>America/Argentina/Buenos_Aires;America/Catamarca>America/Argentina/Catamarca;America/Cordoba>America/Argentina/Cordoba;America/Indianapolis>America/Indiana/Indianapolis;America/Jujuy>America/Argentina/Jujuy;" +
    "America/Knox_IN>America/Indiana/Knox;America/Louisville>America/Kentucky/Louisville;America/Mendoza>America/Argentina/Mendoza;America/Virgin>America/Puerto_Rico;Pacific/Samoa>Pacific/Pago_Pago;Africa/Timbuktu>Africa/Abidjan;America/Argentina/ComodRivadavia>America/Argentina/Catamarca;America/Atka>America/Adak;America/Coral_Harbour>America/Panama;America/Ensenada>America/Tijuana;America/Fort_Wayne>America/Indiana/Indianapolis;America/Montreal>America/Toronto;America/Nipigon>America/Toronto;America/Pangnirtung>America/Iqaluit;America/Porto_Acre>America/Rio_Branco;America/Rainy_River>America/Winnipeg;America/Rosario>America/Argentina/Cordoba;America/Santa_Isabel>America/Tijuana;America/Shiprock>America/Denver;America/Thunder_Bay>America/Toronto;America/Yellowknife>America/Edmonton;Antarctica/South_Pole>Pacific/Auckland;Asia/Choibalsan>Asia/Ulaanbaatar;Asia/Chongqing>Asia/Shanghai;Asia/Harbin>Asia/Shanghai;Asia/Kashgar>Asia/Urumqi;Asia/Tel_Aviv>Asia/Jerusalem;Atlantic/Jan_Mayen>Europe/Berlin;Europe/Belfast>Europe/London;Europe/Tiraspol>Europe/Chisinau;Europe/Uzhgorod>Europe/Kyiv;Europe/Zaporozhye>Europe/Kyiv;Pacific/Enderbury>Pacific/Kanton;Pacific/Johnston>Pacific/Honolulu;Pacific/Yap>Pacific/Port_Moresby;Africa/Asmera>Africa/Nairobi;America/Godthab>America/Nuuk;Asia/Ashkhabad>Asia/Ashgabat;Asia/Calcutta>Asia/Kolkata;Asia/Chungking>Asia/Shanghai;Asia/Dacca>Asia/Dhaka;Asia/Istanbul>Europe/Istanbul;Asia/Katmandu>Asia/Kathmandu;Asia/Macao>Asia/Macau;Asia/Rangoon>Asia/Yangon;Asia/Saigon>Asia/Ho_Chi_Minh;Asia/Thimbu>Asia/Thimphu;Asia/Ujung_Pandang>Asia/Makassar;Asia/Ulan_Bator>Asia/Ulaanbaatar;Atlantic/Faeroe>Atlantic/Faroe;Europe/Kiev>Europe/Kyiv;Europe/Nicosia>Asia/Nicosia;Pacific/Ponape>Pacific/Guadalcanal;Pacific/Truk>Pacific/Port_Moresby;";
  /* ZONES:end */

  /* What the table says after `key`, up to the next semicolon, or null. */
  function lookUp(key) {
    var i = ZONES.indexOf(";" + key);
    if (i < 0) return null;
    i += key.length + 1;
    return ZONES.slice(i, ZONES.indexOf(";", i));
  }
  /* The main city of a time zone, {name, lat, lon}; null for one without a city, such as UTC. */
  function cityOf(zone) {
    var at;
    zone = lookUp(zone + ">") || zone;
    at = lookUp(zone + " ");
    if (!at) return null;
    at = at.split(" ");
    return { name: zone.split("/").pop().replace(/_/g, " "), lat: +at[0], lon: +at[1] };
  }
  /* The city to use instead of the paper's own, or null to keep it: the device is in the paper's own
     time zone, or in one the table does not know. */
  function cityElsewhere(home) {
    var zone;
    try {
      zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
    } catch (e) {
      return null;
    }
    return home && zone && zone !== home ? cityOf(zone) : null;
  }
  function writeName(doc, name) {
    var spots = doc.querySelectorAll("[data-place]"), i;
    for (i = 0; i < spots.length; i++) spots[i].textContent = name;
  }

  function wear(el, p) {
    el.setAttribute("data-theme", p.theme);
    if (el.style && el.style.setProperty) {
      el.style.setProperty("--sky", p.sky);
      el.style.setProperty("--paper", p.paper);
      el.style.setProperty("--wash", p.wash);
      el.style.setProperty("--muted", p.muted);
      el.style.setProperty("--rule", p.rule);
    }
  }

  if (root && root.document) {
    var doc = root.document, el = doc.documentElement;
    var lat = parseFloat(el.getAttribute("data-lat"));
    var lon = parseFloat(el.getAttribute("data-lon"));
    if (isFinite(lat) && isFinite(lon)) {
      var city = cityElsewhere(el.getAttribute("data-tz"));
      if (city) {
        lat = city.lat;
        lon = city.lon;
        /* the script runs in <head>, before the page's words exist */
        doc.addEventListener("DOMContentLoaded", function () { writeName(doc, city.name); });
      }
      wear(el, palette(sunElevation(lat, lon, Date.now())));
    }
  }
})(typeof window === "undefined" ? null : window);
