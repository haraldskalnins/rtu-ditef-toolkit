"""RTU DITEF-specific thesis metadata and localized labels."""

DOCUMENT_CLASS = "rtu"
BUILD_RESOURCES = ("rtu.cls", "drawing_frame.tex")
MAX_SECTION_DEPTH = 2

WORK_TYPES = {
    "bachelor":      dict(lv_up="BAKALAURA DARBS", lv_gen="bakalaura darba", lv_loc="Bakalaura darbā",
                          en_up="BACHELOR'S THESIS", en_gen="Bachelor's thesis", en_nom="The bachelor's thesis",
                          min_pages=50, max_pages=80),
    "master":        dict(lv_up="MAĢISTRA DARBS", lv_gen="maģistra darba", lv_loc="Maģistra darbā",
                          en_up="MASTER'S THESIS", en_gen="Master's thesis", en_nom="The master's thesis",
                          min_pages=70, max_pages=100),
    "diploma":       dict(lv_up="DIPLOMDARBS", lv_gen="diplomdarba", lv_loc="Diplomdarbā",
                          en_up="DIPLOMA THESIS", en_gen="Diploma thesis", en_nom="The diploma thesis",
                          min_pages=None, max_pages=None),
    "qualification": dict(lv_up="KVALIFIKĀCIJAS DARBS", lv_gen="kvalifikācijas darba", lv_loc="Kvalifikācijas darbā",
                          en_up="QUALIFICATION THESIS", en_gen="Qualification thesis", en_nom="The qualification thesis",
                          min_pages=None, max_pages=None),
}

S = {
    "lv": dict(univ="RĪGAS TEHNISKĀ UNIVERSITĀTE",
               faculty_up="DATORZINĀTNES, INFORMĀCIJAS TEHNOLOĢIJAS UN ENERĢĒTIKAS FAKULTĀTE",
               faculty="Datorzinātnes, informācijas tehnoloģijas un enerģētikas fakultāte",
               supervisor="Zinātniskais vadītājs", city="RĪGA", exec_page="izpildes lapa",
               author_label="Noslēguma darba autors", student=dict(m="students", f="studente"),
               sign="(paraksts, datums)", recommended="Noslēguma darbs ieteikts aizstāvēšanai",
               annot="ANOTĀCIJA", abstract="ABSTRACT", abbr="DARBĀ IZMANTOTIE SAĪSINĀJUMI",
               intro="IEVADS", concl="SECINĀJUMI", sources="IZMANTOTIE INFORMĀCIJAS AVOTI",
               apps="PIELIKUMI", drawings="RASĒJUMI", sheet="lapa", stud_apl="stud. apl. nr.",
               prog="studiju programmas", aizgutsno="aizgūts no", modificets="modificēts no"),
    "en": dict(univ="RIGA TECHNICAL UNIVERSITY",
               faculty_up="FACULTY OF COMPUTER SCIENCE, INFORMATION TECHNOLOGY AND ENERGY",
               faculty="Faculty of Computer Science, Information Technology and Energy",
               supervisor="Scientific supervisor", city="RIGA", exec_page="completion page",
               author_label="Author of the thesis", student=dict(m="student", f="student"),
               sign="(signature, date)", recommended="The thesis is recommended for defence",
               annot="ANNOTATION", abstract="ABSTRACT", abbr="ABBREVIATIONS USED IN THE WORK",
               intro="INTRODUCTION", concl="RESULTS AND CONCLUSIONS", sources="REFERENCES",
               apps="APPENDICES", drawings="DRAWINGS", sheet="sheet", stud_apl="student ID",
               prog="study programme", aizgutsno="adapted from", modificets="modified from"),
}

