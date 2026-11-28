"""Hebrew answers of the house (Claude-made, to be checked by a Hebrew speaker): the language of the current answer, the English
templates of the answer code said in Hebrew, the Hebrew room and day names, the fixed Russian phrases in Hebrew, and the Hebrew words of
a phrase as the English words voice_lang already maps to the house's stems. A phrase in Hebrew letters is answered in Hebrew."""
import contextvars
import re

LANG = contextvars.ContextVar("answer_lang", default="")     # set by voice_vad for each answer: "he" makes t() speak Hebrew
HEB = re.compile("[\u05d0-\u05ea]")

HE = {  # i18n  English template -> Hebrew
    "less than a minute": "\u05e4\u05d7\u05d5\u05ea \u05de\u05d3\u05e7\u05d4",  # i18n
    "%d min": "%d \u05d3\u05e7\u05d5\u05ea",  # i18n
    "%d h": "%d \u05e9\u05e2\u05d5\u05ea",  # i18n
    "%d d": "%d \u05d9\u05de\u05d9\u05dd",  # i18n
    "no connection%s": "\u05d0\u05d9\u05df \u05d7\u05d9\u05d1\u05d5\u05e8%s",  # i18n
    ", last data %s ago": ", \u05e0\u05ea\u05d5\u05e0\u05d9\u05dd \u05d0\u05d7\u05e8\u05d5\u05e0\u05d9\u05dd \u05dc\u05e4\u05e0\u05d9 %s",  # i18n
    "no data": "\u05d0\u05d9\u05df \u05e0\u05ea\u05d5\u05e0\u05d9\u05dd",  # i18n
    "no data for %s": "\u05d0\u05d9\u05df \u05e0\u05ea\u05d5\u05e0\u05d9\u05dd \u05db\u05d1\u05e8 %s",  # i18n
    "locked": "\u05e0\u05e2\u05d5\u05dc",  # i18n
    "unlocked": "\u05dc\u05d0 \u05e0\u05e2\u05d5\u05dc",  # i18n
    "muted": "\u05de\u05d5\u05e9\u05ea\u05e7",  # i18n
    "on": "\u05d3\u05dc\u05d5\u05e7",  # i18n
    "off": "\u05db\u05d1\u05d5\u05d9",  # i18n
    "volume": "\u05e2\u05d5\u05e6\u05de\u05d4",  # i18n
    "brightness": "\u05d1\u05d4\u05d9\u05e8\u05d5\u05ea",  # i18n
    "home": "\u05d1\u05d1\u05d9\u05ea",  # i18n
    "away": "\u05dc\u05d0 \u05d1\u05d1\u05d9\u05ea",  # i18n
    "active": "\u05e4\u05e2\u05d9\u05dc",  # i18n
    "no": "\u05dc\u05d0",  # i18n
    "someone is there": "\u05d9\u05e9 \u05de\u05d9\u05e9\u05d4\u05d5",  # i18n
    "nobody": "\u05d0\u05d9\u05df \u05d0\u05e3 \u05d0\u05d7\u05d3",  # i18n
    "motion": "\u05d9\u05e9 \u05ea\u05e0\u05d5\u05e2\u05d4",  # i18n
    "quiet": "\u05e9\u05e7\u05d8",  # i18n
    "door open": "\u05d4\u05d3\u05dc\u05ea \u05e4\u05ea\u05d5\u05d7\u05d4",  # i18n
    "door closed": "\u05d4\u05d3\u05dc\u05ea \u05e1\u05d2\u05d5\u05e8\u05d4",  # i18n
    "set to %s\u00b0": "\u05de\u05db\u05d5\u05d5\u05df \u05dc-%s\u00b0",  # i18n
    "temperature": "\u05d8\u05de\u05e4\u05e8\u05d8\u05d5\u05e8\u05d4",  # i18n
    "humidity": "\u05dc\u05d7\u05d5\u05ea",  # i18n
    "light level": "\u05e2\u05d5\u05e6\u05de\u05ea \u05d0\u05d5\u05e8",  # i18n
    "battery": "\u05e1\u05d5\u05dc\u05dc\u05d4",  # i18n
    "room": "\u05d7\u05d3\u05e8",  # i18n
    "distance": "\u05de\u05e8\u05d7\u05e7",  # i18n
    "set to": "\u05de\u05db\u05d5\u05d5\u05df \u05dc",  # i18n
    "mode": "\u05de\u05e6\u05d1",  # i18n
    "fan": "\u05de\u05d0\u05d5\u05d5\u05e8\u05e8",  # i18n
    "input": "\u05db\u05e0\u05d9\u05e1\u05d4",  # i18n
    "app": "\u05d0\u05e4\u05dc\u05d9\u05e7\u05e6\u05d9\u05d4",  # i18n
    "now playing": "\u05de\u05ea\u05e0\u05d2\u05df \u05e2\u05db\u05e9\u05d9\u05d5",  # i18n
    "door": "\u05d3\u05dc\u05ea",  # i18n
    "state": "\u05de\u05e6\u05d1",  # i18n
    "cooling": "\u05e7\u05d9\u05e8\u05d5\u05e8",  # i18n
    "heating": "\u05d7\u05d9\u05de\u05d5\u05dd",  # i18n
    "drying": "\u05d9\u05d9\u05d1\u05d5\u05e9",  # i18n
    "auto": "\u05d0\u05d5\u05d8\u05d5\u05de\u05d8\u05d9",  # i18n
    "low": "\u05e0\u05de\u05d5\u05da",  # i18n
    "medium": "\u05d1\u05d9\u05e0\u05d5\u05e0\u05d9",  # i18n
    "high": "\u05d2\u05d1\u05d5\u05d4",  # i18n
    "playing": "\u05de\u05ea\u05e0\u05d2\u05df",  # i18n
    "paused": "\u05de\u05d5\u05e9\u05d4\u05d4",  # i18n
    "stopped": "\u05e2\u05e6\u05d5\u05e8",  # i18n
    "no state known, it only takes commands": "\u05d4\u05de\u05e6\u05d1 \u05dc\u05d0 \u05d9\u05d3\u05d5\u05e2, \u05d4\u05d5\u05d0 \u05e8\u05e7 \u05de\u05e7\u05d1\u05dc \u05e4\u05e7\u05d5\u05d3\u05d5\u05ea",  # i18n
    "There are no devices in the %s": "\u05d0\u05d9\u05df \u05de\u05db\u05e9\u05d9\u05e8\u05d9\u05dd \u05d1%s",  # i18n
    "Nothing is %s %s": "\u05e9\u05d5\u05dd \u05d3\u05d1\u05e8 \u05dc\u05d0 %s %s",  # i18n
    "On ": "\u05d3\u05dc\u05d5\u05e7 ",  # i18n
    "Off ": "\u05db\u05d1\u05d5\u05d9 ",  # i18n
    "It is %s %s": "%s %s",  # i18n
    "No temperature data %s": "\u05d0\u05d9\u05df \u05e0\u05ea\u05d5\u05e0\u05d9 \u05d8\u05de\u05e4\u05e8\u05d8\u05d5\u05e8\u05d4 %s",  # i18n
    "Humidity %s is %s": "\u05d4\u05dc\u05d7\u05d5\u05ea %s \u05d4\u05d9\u05d0 %s",  # i18n
    "No humidity data %s": "\u05d0\u05d9\u05df \u05e0\u05ea\u05d5\u05e0\u05d9 \u05dc\u05d7\u05d5\u05ea %s",  # i18n
    "on: ": "\u05d3\u05dc\u05d5\u05e7: ",  # i18n
    "nothing is on": "\u05e9\u05d5\u05dd \u05d3\u05d1\u05e8 \u05dc\u05d0 \u05d3\u05dc\u05d5\u05e7",  # i18n
    "humidity ": "\u05dc\u05d7\u05d5\u05ea ",  # i18n
    "%s degrees": "%s \u05de\u05e2\u05dc\u05d5\u05ea",  # i18n
    " and ": " \u05d5-",  # i18n
    "%s percent": "%s \u05d0\u05d7\u05d5\u05d6",  # i18n
    "No phones with a home marker": "\u05d0\u05d9\u05df \u05d8\u05dc\u05e4\u05d5\u05e0\u05d9\u05dd \u05e2\u05dd \u05e1\u05d9\u05de\u05d5\u05df \u05d1\u05d9\u05ea",  # i18n
    "Home: ": "\u05d1\u05d1\u05d9\u05ea: ",  # i18n
    "Nobody is home": "\u05d0\u05d9\u05df \u05d0\u05e3 \u05d0\u05d7\u05d3 \u05d1\u05d1\u05d9\u05ea",  # i18n
    "No data on who is home": "\u05d0\u05d9\u05df \u05e0\u05ea\u05d5\u05e0\u05d9\u05dd \u05de\u05d9 \u05d1\u05d1\u05d9\u05ea",  # i18n
    "Batteries: ": "\u05e1\u05d5\u05dc\u05dc\u05d5\u05ea: ",  # i18n
    "No battery data": "\u05d0\u05d9\u05df \u05e0\u05ea\u05d5\u05e0\u05d9 \u05e1\u05d5\u05dc\u05dc\u05d4",  # i18n
    "Offline: ": "\u05dc\u05d0 \u05de\u05d7\u05d5\u05d1\u05e8: ",  # i18n
    "Everything is online": "\u05d4\u05db\u05d5\u05dc \u05de\u05d7\u05d5\u05d1\u05e8",  # i18n
    "Open: ": "\u05e4\u05ea\u05d5\u05d7: ",  # i18n
    "Everything is closed": "\u05d4\u05db\u05d5\u05dc \u05e1\u05d2\u05d5\u05e8",  # i18n
    "Lights on": "\u05d0\u05d5\u05e8\u05d5\u05ea \u05d3\u05d5\u05dc\u05e7\u05d9\u05dd",  # i18n
    "On": "\u05d3\u05dc\u05d5\u05e7",  # i18n
    "Lights are off everywhere": "\u05db\u05dc \u05d4\u05d0\u05d5\u05e8\u05d5\u05ea \u05db\u05d1\u05d5\u05d9\u05d9\u05dd",  # i18n
    "Nothing is on": "\u05e9\u05d5\u05dd \u05d3\u05d1\u05e8 \u05dc\u05d0 \u05d3\u05dc\u05d5\u05e7",  # i18n
    "no room": "\u05d1\u05dc\u05d9 \u05d7\u05d3\u05e8",  # i18n
    "Nothing is %s": "\u05e9\u05d5\u05dd \u05d3\u05d1\u05e8 \u05dc\u05d0 %s",  # i18n
    "Off": "\u05db\u05d1\u05d5\u05d9",  # i18n
    "no state": "\u05d0\u05d9\u05df \u05de\u05e6\u05d1",  # i18n
    "No devices": "\u05d0\u05d9\u05df \u05de\u05db\u05e9\u05d9\u05e8\u05d9\u05dd",  # i18n
    "Devices %s": "\u05de\u05db\u05e9\u05d9\u05e8\u05d9\u05dd %s",  # i18n
    "Devices": "\u05de\u05db\u05e9\u05d9\u05e8\u05d9\u05dd",  # i18n
    "I do not know how to answer": "\u05d0\u05e0\u05d9 \u05dc\u05d0 \u05d9\u05d5\u05d3\u05e2 \u05d0\u05d9\u05da \u05dc\u05e2\u05e0\u05d5\u05ea",  # i18n
    "No such device": "\u05d0\u05d9\u05df \u05de\u05db\u05e9\u05d9\u05e8 \u05db\u05d6\u05d4",  # i18n
    "%s saw someone": "%s \u05d6\u05d9\u05d4\u05d4 \u05de\u05d9\u05e9\u05d4\u05d5",  # i18n
    "nobody was left %s": "\u05dc\u05d0 \u05e0\u05e9\u05d0\u05e8 \u05d0\u05e3 \u05d0\u05d7\u05d3 %s",  # i18n
    "%s saw nobody": "%s \u05dc\u05d0 \u05d6\u05d9\u05d4\u05d4 \u05d0\u05e3 \u05d0\u05d7\u05d3",  # i18n
    "%s was %s": "%s %s",  # i18n
    "closed": "\u05e0\u05e1\u05d2\u05e8",  # i18n
    "opened": "\u05e0\u05e4\u05ea\u05d7",  # i18n
    "someone pressed %s": "\u05de\u05d9\u05e9\u05d4\u05d5 \u05dc\u05d7\u05e5 \u05e2\u05dc %s",  # i18n
    "%s fired": "%s \u05d4\u05d5\u05e4\u05e2\u05dc",  # i18n
    "turned on": "\u05d4\u05d3\u05dc\u05d9\u05e7",  # i18n
    "turned off": "\u05db\u05d9\u05d1\u05d4",  # i18n
    "changed": "\u05e9\u05d9\u05e0\u05d4",  # i18n
    "At %d:%02d %s, and a rule %s %s.": "\u05d1\u05e9\u05e2\u05d4 %d:%02d %s, \u05d5\u05db\u05dc\u05dc %s \u05d0\u05ea %s.",  # i18n
    "No rule changed %s lately; it was switched by hand or by its own button.": "\u05e9\u05d5\u05dd \u05db\u05dc\u05dc \u05dc\u05d0 \u05e9\u05d9\u05e0\u05d4 \u05d0\u05ea %s \u05dc\u05d0\u05d7\u05e8\u05d5\u05e0\u05d4; \u05d4\u05d5\u05d0 \u05d4\u05d5\u05e4\u05e2\u05dc \u05d9\u05d3\u05e0\u05d9\u05ea \u05d0\u05d5 \u05d1\u05db\u05e4\u05ea\u05d5\u05e8 \u05e9\u05dc\u05d5.",  # i18n
    "It is %d:%02d.": "\u05d4\u05e9\u05e2\u05d4 %d:%02d.",  # i18n
    "Today is %s, %s.": "\u05d4\u05d9\u05d5\u05dd %s, %s.",  # i18n
    "Today is %s.": "\u05d4\u05d9\u05d5\u05dd %s.",  # i18n
    "clear": "\u05d1\u05d4\u05d9\u05e8",  # i18n
    "mostly clear": "\u05d1\u05d4\u05d9\u05e8 \u05d1\u05e8\u05d5\u05d1\u05d5",  # i18n
    "partly cloudy": "\u05de\u05e2\u05d5\u05e0\u05df \u05d7\u05dc\u05e7\u05d9\u05ea",  # i18n
    "overcast": "\u05de\u05e2\u05d5\u05e0\u05df",  # i18n
    "fog": "\u05e2\u05e8\u05e4\u05dc",  # i18n
    "freezing fog": "\u05e2\u05e8\u05e4\u05dc \u05e7\u05d5\u05e4\u05d0",  # i18n
    "light drizzle": "\u05d8\u05e4\u05d8\u05d5\u05e3 \u05e7\u05dc",  # i18n
    "drizzle": "\u05d8\u05e4\u05d8\u05d5\u05e3",  # i18n
    "dense drizzle": "\u05d8\u05e4\u05d8\u05d5\u05e3 \u05d7\u05d6\u05e7",  # i18n
    "light freezing drizzle": "\u05d8\u05e4\u05d8\u05d5\u05e3 \u05e7\u05d5\u05e4\u05d0 \u05e7\u05dc",  # i18n
    "freezing drizzle": "\u05d8\u05e4\u05d8\u05d5\u05e3 \u05e7\u05d5\u05e4\u05d0",  # i18n
    "light rain": "\u05d2\u05e9\u05dd \u05e7\u05dc",  # i18n
    "rain": "\u05d2\u05e9\u05dd",  # i18n
    "heavy rain": "\u05d2\u05e9\u05dd \u05d7\u05d6\u05e7",  # i18n
    "light freezing rain": "\u05d2\u05e9\u05dd \u05e7\u05d5\u05e4\u05d0 \u05e7\u05dc",  # i18n
    "freezing rain": "\u05d2\u05e9\u05dd \u05e7\u05d5\u05e4\u05d0",  # i18n
    "light snow": "\u05e9\u05dc\u05d2 \u05e7\u05dc",  # i18n
    "snow": "\u05e9\u05dc\u05d2",  # i18n
    "heavy snow": "\u05e9\u05dc\u05d2 \u05db\u05d1\u05d3",  # i18n
    "snow grains": "\u05d2\u05e8\u05d2\u05e8\u05d9 \u05e9\u05dc\u05d2",  # i18n
    "light showers": "\u05de\u05de\u05d8\u05e8\u05d9\u05dd \u05e7\u05dc\u05d9\u05dd",  # i18n
    "rain showers": "\u05de\u05de\u05d8\u05e8\u05d9\u05dd",  # i18n
    "violent showers": "\u05de\u05de\u05d8\u05e8\u05d9\u05dd \u05e2\u05d6\u05d9\u05dd",  # i18n
    "light snow showers": "\u05de\u05de\u05d8\u05e8\u05d9 \u05e9\u05dc\u05d2 \u05e7\u05dc\u05d9\u05dd",  # i18n
    "heavy snow showers": "\u05de\u05de\u05d8\u05e8\u05d9 \u05e9\u05dc\u05d2 \u05db\u05d1\u05d3\u05d9\u05dd",  # i18n
    "thunderstorm": "\u05e1\u05d5\u05e4\u05ea \u05e8\u05e2\u05de\u05d9\u05dd",  # i18n
    "thunderstorm with hail": "\u05e1\u05d5\u05e4\u05ea \u05e8\u05e2\u05de\u05d9\u05dd \u05e2\u05dd \u05d1\u05e8\u05d3",  # i18n
    "severe thunderstorm with hail": "\u05e1\u05d5\u05e4\u05ea \u05e8\u05e2\u05de\u05d9\u05dd \u05d7\u05d6\u05e7\u05d4 \u05e2\u05dd \u05d1\u05e8\u05d3",  # i18n
    "no %s": "\u05d1\u05dc\u05d9 %s",  # i18n
    "%s is possible": "\u05d9\u05d9\u05ea\u05db\u05df %s",  # i18n
    "%s expected": "\u05e6\u05e4\u05d5\u05d9 %s",  # i18n
    "I have no weather data right now": "\u05d0\u05d9\u05df \u05dc\u05d9 \u05db\u05e8\u05d2\u05e2 \u05e0\u05ea\u05d5\u05e0\u05d9 \u05de\u05d6\u05d2 \u05d0\u05d5\u05d5\u05d9\u05e8",  # i18n
    "%d degrees": "%d \u05de\u05e2\u05dc\u05d5\u05ea",  # i18n
    "It is %d\u00b0 outside": "\u05d1\u05d7\u05d5\u05e5 %d\u00b0",  # i18n
    "It is %s outside": "\u05d1\u05d7\u05d5\u05e5 %s",  # i18n
    "no rain": "\u05d1\u05dc\u05d9 \u05d2\u05e9\u05dd",  # i18n
    "Now %d\u00b0, %s": "\u05e2\u05db\u05e9\u05d9\u05d5 %d\u00b0, %s",  # i18n
    "Now %s, %s": "\u05e2\u05db\u05e9\u05d9\u05d5 %s, %s",  # i18n
    "No forecast for %s": "\u05d0\u05d9\u05df \u05ea\u05d7\u05d6\u05d9\u05ea \u05dc%s",  # i18n
    "%d to %d": "%d \u05e2\u05d3 %d",  # i18n
    "%s up to %d, %s": "%s \u05e2\u05d3 %d, %s",  # i18n
    "It is raining now": "\u05e2\u05db\u05e9\u05d9\u05d5 \u05d9\u05d5\u05e8\u05d3 \u05d2\u05e9\u05dd",  # i18n
    "Today": "\u05d4\u05d9\u05d5\u05dd",  # i18n
    "Tomorrow": "\u05de\u05d7\u05e8",  # i18n
    "No forecast": "\u05d0\u05d9\u05df \u05ea\u05d7\u05d6\u05d9\u05ea",  # i18n
    "No forecast for the evening": "\u05d0\u05d9\u05df \u05ea\u05d7\u05d6\u05d9\u05ea \u05dc\u05e2\u05e8\u05d1",  # i18n
    "This evening: %s, %s (%d%%)": "\u05d4\u05e2\u05e8\u05d1: %s, %s (%d%%)",  # i18n
    "This evening %s, %s": "\u05d4\u05e2\u05e8\u05d1 %s, %s",  # i18n
    "around %d": "\u05d1\u05e2\u05e8\u05da %d",  # i18n
    "Locked": "\u05e0\u05e0\u05e2\u05dc",  # i18n
    "Unlocked": "\u05e0\u05e4\u05ea\u05d7",  # i18n
    "Turned on": "\u05d4\u05d5\u05d3\u05dc\u05e7",  # i18n
    "Turned off": "\u05db\u05d5\u05d1\u05d4",  # i18n
    "%s %d devices": "%s %d \u05de\u05db\u05e9\u05d9\u05e8\u05d9\u05dd",  # i18n
    "%s is already %s": "%s \u05db\u05d1\u05e8 %s",  # i18n
    "volume %d": "\u05e2\u05d5\u05e6\u05de\u05d4 %d",  # i18n
    "mode %s": "\u05de\u05e6\u05d1 %s",  # i18n
    "%s did not respond": "%s \u05dc\u05d0 \u05d4\u05d2\u05d9\u05d1",  # i18n
    "Turn everything off except %s?": "\u05dc\u05db\u05d1\u05d5\u05ea \u05d4\u05db\u05d5\u05dc \u05d7\u05d5\u05e5 \u05de-%s?",  # i18n
    "Turn everything off?": "\u05dc\u05db\u05d1\u05d5\u05ea \u05d4\u05db\u05d5\u05dc?",  # i18n
    "Lock": "\u05dc\u05e0\u05e2\u05d5\u05dc",  # i18n
    "Unlock": "\u05dc\u05e4\u05ea\u05d5\u05d7",  # i18n
    "Turn on": "\u05dc\u05d4\u05d3\u05dc\u05d9\u05e7",  # i18n
    "Turn off": "\u05dc\u05db\u05d1\u05d5\u05ea",  # i18n
    "Set %s %s to %s": "\u05dc\u05db\u05d5\u05d5\u05df \u05d0\u05ea %s (%s) \u05dc-%s",  # i18n
    "%s?": "%s?",  # i18n
    "The model did not answer in time.": "\u05d4\u05de\u05d5\u05d3\u05dc \u05dc\u05d0 \u05e2\u05e0\u05d4 \u05d1\u05d6\u05de\u05df.",  # i18n
    "The model is not available now.": "\u05d4\u05de\u05d5\u05d3\u05dc \u05dc\u05d0 \u05d6\u05de\u05d9\u05df \u05e2\u05db\u05e9\u05d9\u05d5.",  # i18n
    "The model did not answer.": "\u05d4\u05de\u05d5\u05d3\u05dc \u05dc\u05d0 \u05e2\u05e0\u05d4.",  # i18n
}
ROOMS = {  # i18n  English room -> Hebrew room (no preposition: b- is put in front)
    "bedroom": "\u05d7\u05d3\u05e8 \u05d4\u05e9\u05d9\u05e0\u05d4",  # i18n
    "kitchen": "\u05de\u05d8\u05d1\u05d7",  # i18n
    "living room": "\u05e1\u05dc\u05d5\u05df",  # i18n
    "bathroom": "\u05d7\u05d3\u05e8 \u05d4\u05e8\u05d7\u05e6\u05d4",  # i18n
    "hallway": "\u05de\u05e1\u05d3\u05e8\u05d5\u05df",  # i18n
    "yard": "\u05d7\u05e6\u05e8",  # i18n
    "kids room": "\u05d7\u05d3\u05e8 \u05d4\u05d9\u05dc\u05d3\u05d9\u05dd",  # i18n
    "study": "\u05d7\u05d3\u05e8 \u05d4\u05e2\u05d1\u05d5\u05d3\u05d4",  # i18n
    "entrance hall": "\u05db\u05e0\u05d9\u05e1\u05d4",  # i18n
    "balcony": "\u05de\u05e8\u05e4\u05e1\u05ea",  # i18n
    "toilet": "\u05e9\u05d9\u05e8\u05d5\u05ea\u05d9\u05dd",  # i18n
    "hall": "\u05e1\u05dc\u05d5\u05df",  # i18n
}
MONTHS = ("\u05d1\u05d9\u05e0\u05d5\u05d0\u05e8", "\u05d1\u05e4\u05d1\u05e8\u05d5\u05d0\u05e8", "\u05d1\u05de\u05e8\u05e5", "\u05d1\u05d0\u05e4\u05e8\u05d9\u05dc", "\u05d1\u05de\u05d0\u05d9", "\u05d1\u05d9\u05d5\u05e0\u05d9", "\u05d1\u05d9\u05d5\u05dc\u05d9", "\u05d1\u05d0\u05d5\u05d2\u05d5\u05e1\u05d8", "\u05d1\u05e1\u05e4\u05d8\u05de\u05d1\u05e8", "\u05d1\u05d0\u05d5\u05e7\u05d8\u05d5\u05d1\u05e8", "\u05d1\u05e0\u05d5\u05d1\u05de\u05d1\u05e8", "\u05d1\u05d3\u05e6\u05de\u05d1\u05e8")  # i18n  with b-: '28 bnovember'
DAYS = ("\u05d9\u05d5\u05dd \u05e9\u05e0\u05d9", "\u05d9\u05d5\u05dd \u05e9\u05dc\u05d9\u05e9\u05d9", "\u05d9\u05d5\u05dd \u05e8\u05d1\u05d9\u05e2\u05d9", "\u05d9\u05d5\u05dd \u05d7\u05de\u05d9\u05e9\u05d9", "\u05d9\u05d5\u05dd \u05e9\u05d9\u05e9\u05d9", "\u05e9\u05d1\u05ea", "\u05d9\u05d5\u05dd \u05e8\u05d0\u05e9\u05d5\u05df")  # i18n  Monday first
WORDS = {  # i18n  Hebrew word of a phrase -> the English word voice_lang maps to a stem
    "\u05de\u05d8\u05d1\u05d7": "kitchen",  # i18n
    "\u05d7\u05d3\u05e8 \u05e9\u05d9\u05e0\u05d4": "bedroom",  # i18n
    "\u05d7\u05d3\u05e8 \u05d4\u05e9\u05d9\u05e0\u05d4": "bedroom",  # i18n
    "\u05e1\u05dc\u05d5\u05df": "salon",  # i18n
    "\u05d0\u05de\u05d1\u05d8\u05d9\u05d4": "bathroom",  # i18n
    "\u05d7\u05d3\u05e8 \u05e8\u05d7\u05e6\u05d4": "bathroom",  # i18n
    "\u05d7\u05d3\u05e8 \u05d4\u05e8\u05d7\u05e6\u05d4": "bathroom",  # i18n
    "\u05de\u05e7\u05dc\u05d7\u05ea": "bathroom",  # i18n
    "\u05de\u05e1\u05d3\u05e8\u05d5\u05df": "hall",  # i18n
    "\u05d7\u05e6\u05e8": "yard",  # i18n
    "\u05d2\u05d9\u05e0\u05d4": "garden",  # i18n
    "\u05d0\u05d5\u05e8": "light",  # i18n
    "\u05d0\u05d5\u05e8\u05d5\u05ea": "light",  # i18n
    "\u05de\u05e0\u05d5\u05e8\u05d4": "lamp",  # i18n
    "\u05de\u05e0\u05d5\u05e8\u05d5\u05ea": "lamp",  # i18n
    "\u05ea\u05d0\u05d5\u05e8\u05d4": "light",  # i18n
    "\u05d1\u05d5\u05d9\u05dc\u05e8": "boiler",  # i18n
    "\u05d3\u05d5\u05d3": "boiler",  # i18n
    "\u05d8\u05dc\u05d5\u05d5\u05d9\u05d6\u05d9\u05d4": "tv",  # i18n
    "\u05de\u05d6\u05d2\u05df": "conditioner",  # i18n
    "\u05de\u05d2\u05e8\u05e1\u05d4": "shredder",  # i18n
    "\u05de\u05e0\u05e2\u05d5\u05dc": "lock",  # i18n
    "\u05d3\u05dc\u05ea": "door",  # i18n
}
FIXED = {  # i18n  the fixed Russian phrases of the house -> Hebrew
    "\u041d\u0435 \u043f\u043e\u043d\u044f\u043b\u0430.": "\u05dc\u05d0 \u05d4\u05d1\u05e0\u05ea\u05d9.",  # i18n
    "\u041f\u043e\u043d\u044f\u0442\u043d\u043e.": "\u05d4\u05d1\u05e0\u05ea\u05d9.",  # i18n
    "\u0421\u0434\u0435\u043b\u0430\u043d\u043e.": "\u05d1\u05d5\u05e6\u05e2.",  # i18n
    "\u041e\u0442\u043c\u0435\u043d\u0435\u043d\u043e.": "\u05d1\u05d5\u05d8\u05dc.",  # i18n
    "\u0412\u043e\u043f\u0440\u043e\u0441 \u0443\u0441\u0442\u0430\u0440\u0435\u043b.": "\u05d4\u05e9\u05d0\u05dc\u05d4 \u05db\u05d1\u05e8 \u05dc\u05d0 \u05d1\u05ea\u05d5\u05e7\u05e3.",  # i18n
    "\u041d\u0435 \u0440\u0430\u0441\u0441\u043b\u044b\u0448\u0430\u043b\u0430.": "\u05dc\u05d0 \u05e9\u05de\u05e2\u05ea\u05d9.",  # i18n
    "\u041d\u0435 \u043f\u043e\u043d\u044f\u043b\u0430, \u043a\u0440\u043e\u043c\u0435 \u0447\u0435\u0433\u043e \u0432\u044b\u043a\u043b\u044e\u0447\u0438\u0442\u044c.": "\u05dc\u05d0 \u05d4\u05d1\u05e0\u05ea\u05d9 \u05de\u05d4 \u05dc\u05d4\u05e9\u05d0\u05d9\u05e8 \u05d3\u05dc\u05d5\u05e7.",  # i18n
    "\u0413\u0434\u0435? \u0421\u043a\u0430\u0436\u0438, \u043d\u0430\u043f\u0440\u0438\u043c\u0435\u0440: \u0432\u043a\u043b\u044e\u0447\u0438 \u0441\u0432\u0435\u0442 \u043d\u0430 \u043a\u0443\u0445\u043d\u0435.": "\u05d0\u05d9\u05e4\u05d4? \u05ea\u05d2\u05d9\u05d3 \u05dc\u05de\u05e9\u05dc: \u05ea\u05d3\u05dc\u05d9\u05e7 \u05d0\u05ea \u05d4\u05d0\u05d5\u05e8 \u05d1\u05de\u05d8\u05d1\u05d7.",  # i18n
    "\u041c\u043e\u0434\u0435\u043b\u044c \u0435\u0449\u0451 \u0437\u0430\u0433\u0440\u0443\u0436\u0430\u0435\u0442\u0441\u044f \u0438\u043b\u0438 \u0437\u0430\u043d\u044f\u0442\u0430: \u0441\u043f\u0440\u043e\u0441\u0438 \u0447\u0435\u0440\u0435\u0437 \u043c\u0438\u043d\u0443\u0442\u0443.": "\u05d4\u05de\u05d5\u05d3\u05dc \u05e2\u05d3\u05d9\u05d9\u05df \u05e0\u05d8\u05e2\u05df \u05d0\u05d5 \u05e2\u05e1\u05d5\u05e7: \u05e9\u05d0\u05dc \u05e9\u05d5\u05d1 \u05d1\u05e2\u05d5\u05d3 \u05d3\u05e7\u05d4.",  # i18n
    "\u041c\u043e\u0434\u0435\u043b\u044c \u0441\u0435\u0439\u0447\u0430\u0441 \u043d\u0435\u0434\u043e\u0441\u0442\u0443\u043f\u043d\u0430.": "\u05d4\u05de\u05d5\u05d3\u05dc \u05dc\u05d0 \u05d6\u05de\u05d9\u05df \u05e2\u05db\u05e9\u05d9\u05d5.",  # i18n
    "\u041d\u0435 \u043f\u043e\u043d\u044f\u043b\u0430, \u043e \u0447\u0451\u043c \u0432\u044b. \u041c\u043e\u0436\u043d\u043e \u0442\u0430\u043a: \u00ab\u043a\u0442\u043e \u0434\u043e\u043c\u0430\u00bb, \u00ab\u043a\u0430\u043a\u0430\u044f \u0442\u0435\u043c\u043f\u0435\u0440\u0430\u0442\u0443\u0440\u0430 \u0432 \u0441\u043f\u0430\u043b\u044c\u043d\u0435\u00bb, \u00ab\u0447\u0442\u043e \u0432\u043a\u043b\u044e\u0447\u0435\u043d\u043e\u00bb, \u00ab\u0432\u044b\u043a\u043b\u044e\u0447\u0438 \u0441\u0432\u0435\u0442 \u043d\u0430 \u043a\u0443\u0445\u043d\u0435\u00bb.": "\u05dc\u05d0 \u05d4\u05d1\u05e0\u05ea\u05d9 \u05dc\u05de\u05d4 \u05d4\u05ea\u05db\u05d5\u05d5\u05e0\u05ea. \u05d0\u05e4\u05e9\u05e8 \u05db\u05da: \u00ab\u05de\u05d9 \u05d1\u05d1\u05d9\u05ea\u00bb, \u00ab\u05de\u05d4 \u05d4\u05d8\u05de\u05e4\u05e8\u05d8\u05d5\u05e8\u05d4 \u05d1\u05d7\u05d3\u05e8 \u05d4\u05e9\u05d9\u05e0\u05d4\u00bb, \u00ab\u05de\u05d4 \u05d3\u05dc\u05d5\u05e7\u00bb, \u00ab\u05ea\u05db\u05d1\u05d4 \u05d0\u05ea \u05d4\u05d0\u05d5\u05e8 \u05d1\u05de\u05d8\u05d1\u05d7\u00bb.",  # i18n
}
PREFIX = (("\u0421\u0434\u0435\u043b\u0430\u043d\u043e: ", "\u05d1\u05d5\u05e6\u05e2: "), ("\u041d\u0435 \u0432\u044b\u0448\u043b\u043e: ", "\u05e0\u05db\u05e9\u05dc: "))  # i18n
YES = ("\u05db\u05df", "\u05d1\u05d8\u05d7", "\u05e0\u05db\u05d5\u05df", "\u05d0\u05d5\u05e7\u05d9\u05d9", "\u05d9\u05d0\u05dc\u05dc\u05d4", "\u05e1\u05d1\u05d1\u05d4", "\u05ea\u05e2\u05e9\u05d4")  # i18n  a yes to the house's question
NO = ("\u05dc\u05d0", "\u05d1\u05d9\u05d8\u05d5\u05dc", "\u05e2\u05d6\u05d5\u05d1", "\u05ea\u05d1\u05d8\u05dc")  # i18n
ASPECTS = (("humidity", re.compile("\u05dc\u05d7\u05d5\u05ea")), ("temp", re.compile("\u05d8\u05de\u05e4\u05e8\u05d8\u05d5\u05e8|\u05de\u05e2\u05dc\u05d5\u05ea|\\b\u05d7\u05dd\\b|\\b\u05e7\u05e8\\b")), ("off", re.compile("\u05db\u05d1\u05d5\u05d9|\u05db\u05d1\u05d5\u05d9\u05d9\u05dd|\u05db\u05d1\u05d5\u05d9\u05d5\u05ea|\u05dc\u05d0 \u05d3\u05dc\u05d5\u05e7")), ("on", re.compile("\u05d3\u05dc\u05d5\u05e7|\u05d3\u05d5\u05dc\u05e7|\u05d3\u05dc\u05d5\u05e7\u05d9\u05dd|\u05d3\u05d5\u05dc\u05e7\u05d9\u05dd|\u05e4\u05d5\u05e2\u05dc|\u05e4\u05d5\u05e2\u05dc\u05d9\u05dd|\u05e4\u05d5\u05e2\u05dc\u05d5\u05ea")))  # i18n  what of a room a Hebrew phrase asks, in this order
DAY_WORDS = (("tomorrow", re.compile("\u05de\u05d7\u05e8")), ("evening", re.compile("\u05e2\u05e8\u05d1|\u05d4\u05dc\u05d9\u05dc\u05d4")), ("today", re.compile("\u05d4\u05d9\u05d5\u05dd")), ("now", re.compile("\u05e2\u05db\u05e9\u05d9\u05d5|\u05db\u05e8\u05d2\u05e2")))  # i18n  the day of a Hebrew weather question
RAIN = re.compile("\u05d2\u05e9\u05dd|\u05e9\u05dc\u05d2|\u05de\u05d8\u05e8\u05d9|\u05de\u05de\u05d8\u05e8|\u05e1\u05d5\u05e4|\u05d1\u05e8\u05d3")  # i18n
TEMP = re.compile("\u05d8\u05de\u05e4\u05e8\u05d8\u05d5\u05e8|\u05de\u05e2\u05dc\u05d5\u05ea|\u05db\u05de\u05d4 \u05d7\u05dd|\u05db\u05de\u05d4 \u05e7\u05e8")  # i18n
TRANSLIT = {  # i18n  a Russian letter as Hebrew letters (a name the Hebrew voice can read)
    "\u0430": "\u05d0",  # i18n
    "\u0431": "\u05d1",  # i18n
    "\u0432": "\u05d5",  # i18n
    "\u0433": "\u05d2",  # i18n
    "\u0434": "\u05d3",  # i18n
    "\u0435": "",  # i18n
    "\u0451": "\u05d9\u05d5",  # i18n
    "\u0436": "\u05d6'",  # i18n
    "\u0437": "\u05d6",  # i18n
    "\u0438": "\u05d9",  # i18n
    "\u0439": "\u05d9",  # i18n
    "\u043a": "\u05e7",  # i18n
    "\u043b": "\u05dc",  # i18n
    "\u043c": "\u05de",  # i18n
    "\u043d": "\u05e0",  # i18n
    "\u043e": "\u05d5",  # i18n
    "\u043f": "\u05e4",  # i18n
    "\u0440": "\u05e8",  # i18n
    "\u0441": "\u05e1",  # i18n
    "\u0442": "\u05d8",  # i18n
    "\u0443": "\u05d5",  # i18n
    "\u0444": "\u05e4",  # i18n
    "\u0445": "\u05d7",  # i18n
    "\u0446": "\u05e6",  # i18n
    "\u0447": "\u05e6'",  # i18n
    "\u0448": "\u05e9",  # i18n
    "\u0449": "\u05e9",  # i18n
    "\u044a": "",  # i18n
    "\u044b": "\u05d9",  # i18n
    "\u044c": "",  # i18n
    "\u044d": "\u05d0",  # i18n
    "\u044e": "\u05d9\u05d5",  # i18n
    "\u044f": "\u05d9\u05d0",  # i18n
}
FINAL = {  # i18n  the final form of a letter at the end of a word
    "\u05db": "\u05da",  # i18n
    "\u05de": "\u05dd",  # i18n
    "\u05e0": "\u05df",  # i18n
    "\u05e4": "\u05e3",  # i18n
    "\u05e6": "\u05e5",  # i18n
}
QUESTION = re.compile("\\?|^\\s*(\u05de\u05d4|\u05de\u05d9|\u05d0\u05d9\u05e4\u05d4|\u05d4\u05d0\u05dd|\u05db\u05de\u05d4|\u05dc\u05de\u05d4|\u05de\u05ea\u05d9|\u05d0\u05d9\u05d6\u05d4|\u05d0\u05d9\u05d6\u05d5|\u05d0\u05d9\u05dc\u05d5|\u05d9\u05e9|\u05ea\u05d2\u05d9\u05d3|\u05ea\u05d2\u05d9\u05d3\u05d9)\\b")  # i18n  a Hebrew question: a question mark or a question word first


def on() -> bool:
    """The current answer is in Hebrew."""
    return LANG.get() == "he"


def t(s):
    """An English template of the answer code in the language of the current answer (Hebrew when it has one, else as it is)."""
    return HE.get(s, s) if on() and isinstance(s, str) else s


def translit(text: str) -> str:
    """Russian letters as Hebrew ones (a vowel at the start of a word gets its alef), the final forms at word ends; the rest as it is."""
    out = []
    for word in re.split("(\\s+)", text):
        w = []
        for i, ch in enumerate(word):
            low = ch.lower()
            if low not in TRANSLIT:
                w.append(ch)
                continue
            h = TRANSLIT[low] or ("\u05d0" if i == 0 and low == "\u0435" else "")  # i18n  alef for a word-initial e
            if i == 0 and low in "\u043e\u0443\u0438\u044b\u0451\u044e\u044f":  # i18n  o u i y yo yu ya
                h = "\u05d0" + h
            w.append(h)
        s = "".join(w)
        if s and s[-1] in FINAL:
            s = s[:-1] + FINAL[s[-1]]
        out.append(s)
    return "".join(out)


def cyr(text) -> bool:
    return bool(text) and bool(re.search("[\u0400-\u04ff]", text))  # i18n  a Russian letter


def name(text: str) -> str:
    """A name in a Hebrew answer: Russian letters are transliterated, anything else is kept."""
    return translit(text) if cyr(text) else text


def room(en_room: str) -> str:
    """The Hebrew name of a room given by its English name (voice_state.room_en), else the name itself (transliterated)."""
    return ROOMS.get(en_room.lower(), name(en_room))


def words(text: str) -> list:
    """The English words (voice_lang.EN_STEMS) of the Hebrew room/device words of a phrase: two-word names first, then single words with
    their one-letter prefixes (b-, h-, l-, v-, m-, k-, sh-) taken off."""
    toks = re.findall("[\u05d0-\u05ea]+", text)
    out = []
    for i, w in enumerate(toks):
        pair = (w + " " + toks[i + 1]) if i + 1 < len(toks) else ""
        for cand in ([pair] if pair else []) + [w]:
            base = cand
            for _ in range(2):
                if base in WORDS:
                    break
                if len(base) > 2 and base[0] in "\u05d1\u05d4\u05dc\u05d5\u05de\u05db\u05e9":  # i18n  b h l v m k sh
                    base = base[1:]
            if base in WORDS:
                out.append(WORDS[base])
                break
    return out


def aspect(text: str):
    """What of a room a Hebrew phrase asks (voice_state.aspect_of): humidity | temp | off | on | None."""
    return next((a for a, r in ASPECTS if r.search(text)), None)


def weather_flags(text: str) -> dict:
    """The day, rain and temperature words of a Hebrew weather question (voice_weather.flags_of)."""
    rain = bool(RAIN.search(text))
    return {"day": next((d for d, r in DAY_WORDS if r.search(text)), None), "rain": rain, "temp": bool(TEMP.search(text)) and not rain}


def tr(text):
    """A fixed Russian phrase of the house in Hebrew; anything else as it is."""
    if not text:
        return text
    if text in FIXED:
        return FIXED[text]
    for ru, he in PREFIX:
        if text.startswith(ru):
            return he + text[len(ru):]
    return text
