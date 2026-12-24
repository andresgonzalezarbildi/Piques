"""Profile choices and conservative suggestions from the text of a CV."""
import re

from domain import LEVELS, MODES, norm


ROLE_GROUPS = {
    "dev": """Desarrollador de software|Desarrollador backend|Desarrollador frontend|Desarrollador full stack|Desarrollador web|Desarrollador móvil|Desarrollador Android|Desarrollador iOS|Desarrollador Python|Desarrollador Java|Desarrollador .NET|Desarrollador JavaScript|Desarrollador React|Desarrollador Angular|Desarrollador Node.js|Desarrollador PHP|Desarrollador Ruby|Desarrollador Go|Desarrollador WordPress|Desarrollador de videojuegos|Ingeniero de software|Arquitecto de software|Ingeniero DevOps|Ingeniero cloud|Ingeniero SRE|Ingeniero de plataforma|Administrador de sistemas|Administrador de redes|Administrador de bases de datos|Analista QA|QA Automation|Tester de software|Analista de ciberseguridad|Analista funcional|Analista de sistemas|Soporte técnico|Especialista en implementación|Analista de soporte|Diseñador UX/UI|Investigador UX|Diseñador de producto|Product Manager|Product Owner|Scrum Master|Project Manager""",
    "data": """Analista de datos|Ingeniero de datos|Desarrollador ETL|Desarrollador BI|Analista BI|Analytics Engineer|Científico de datos|Ingeniero de machine learning|Especialista en inteligencia artificial|Consultor de inteligencia artificial|Analista de producto|Analista de fraude|Analista de riesgos|Analista estadístico|Analista de investigación|Analista de reporting|Analista de marketing|Analista de costos|Analista financiero|Analista de precios|Analista comercial|Analista contable|Analista de operaciones|Analista de logística|Analista de inventario|Analista de compras|Data Steward|Especialista en calidad de datos""",
    "automation": """Analista de automatización|Desarrollador RPA|Consultor RPA|Analista de procesos|Especialista Power Platform|Desarrollador Power Automate|Desarrollador Power Apps|Consultor ERP|Consultor SAP|Analista de mejora continua|Analista de transformación digital|Analista BPM|Especialista en integraciones|Desarrollador de integraciones|Analista de back office|Asistente administrativo|Auxiliar administrativo|Administrativo contable|Auxiliar contable|Asistente de dirección|Asistente de recursos humanos|Especialista de selección|Recepcionista|Ejecutivo de cuentas|Ejecutivo comercial|Representante de ventas|Atención al cliente|Customer Success|Community Manager|Diseñador gráfico|Redactor de contenidos|Coordinador de operaciones|Coordinador logístico|Auxiliar de depósito|Encargado de depósito|Supervisor de producción|Inspector de calidad|Técnico electricista|Técnico de mantenimiento|Técnico industrial|Cajero|Vendedor|Repositor|Cocinero|Ayudante de cocina|Bartender|Mozo|Recepcionista de hotel|Agente de reservas|Supervisor de limpieza|Docente|Traductor""",
}
ROLES_BY_GROUP = {group: entries.split("|") for group, entries in ROLE_GROUPS.items()}
ROLE_ALIASES = {
    "Desarrollador de software": ("Software Developer", "programador"),
    "Ingeniero de software": ("Software Engineer",),
    "Desarrollador backend": ("Backend Developer", "Backend Engineer", "Back-end Developer"),
    "Desarrollador frontend": ("Frontend Developer", "Front-end Developer", "Frontend Engineer"),
    "Desarrollador full stack": ("Full Stack Developer", "Fullstack Developer", "Full-Stack Engineer"),
    "Desarrollador React": ("React Developer", "React Engineer"),
    "Analista QA": ("QA Analyst", "QA Engineer"),
    "Ingeniero DevOps": ("DevOps Engineer",),
    "Analista de datos": ("Data Analyst",),
    "Ingeniero de datos": ("Data Engineer",),
    "Desarrollador ETL": ("ETL Developer",),
    "Desarrollador BI": ("BI Developer", "Power BI Developer"),
    "Analista BI": ("BI Analyst", "Business Intelligence Analyst"),
    "Científico de datos": ("Data Scientist",),
    "Ingeniero de machine learning": ("Machine Learning Engineer", "ML Engineer"),
    "Especialista en inteligencia artificial": ("AI Engineer", "Ingeniero de IA", "Forward Deployed AI", "Applied AI"),
    "Consultor de inteligencia artificial": ("AI Consultant", "Forward Deployed AI", "AI Business Consultant", "Business Consultant"),
    "Analista de automatización": ("Automation Analyst", "Process Automation", "Workflow Optimization", "AI Implementation", "Forward Deployed AI"),
    "Desarrollador RPA": ("RPA Developer",),
    "Consultor RPA": ("RPA Consultant",),
    "Analista de procesos": ("Process Analyst", "Business Process Analyst"),
    "Especialista Power Platform": ("Power Platform Specialist", "Power Platform Developer"),
    "Analista de back office": ("Back Office Analyst",),
    "Asistente administrativo": ("Administrative Assistant",),
    "Analista financiero": ("Financial Analyst",),
    "Analista funcional": ("Business Analyst",),
    "Atención al cliente": ("Customer Support", "Customer Service"),
    "Auxiliar de depósito": ("Warehouse Assistant",),
    "Agente de reservas": ("Reservations Agent",),
}
SKILLS = """Python|SQL|Java|C|C++|C#|JavaScript|TypeScript|HTML|CSS|PHP|Go|Ruby|Rust|Kotlin|Swift|Scala|R|MATLAB|Octave|Bash|PowerShell|Flask|Django|FastAPI|Spring Boot|ASP.NET|Node.js|Express|React|Next.js|Angular|Vue.js|Svelte|Laravel|Ruby on Rails|Flutter|React Native|PostgreSQL|MySQL|SQLite|SQL Server|Oracle Database|MongoDB|Redis|BigQuery|Snowflake|Databricks|Spark|Hadoop|dbt|Airflow|ETL|ELT|Apache Kafka|Pandas|NumPy|scikit-learn|PyTorch|TensorFlow|NLP|Machine Learning|Estadística|Visualización de datos|Tableau|Looker Studio|Power BI|DAX|Git|GitHub|GitHub Actions|GitLab|Docker|Kubernetes|AWS|Azure|Google Cloud|Google Apps Script|Linux|Redes|Selenium|Playwright|Cypress|Pytest|Testing manual|API REST|GraphQL|OAuth|CI/CD|Terraform|Ansible|Figma|UX Research|Prototipado|Adobe Photoshop|Illustrator|Canva|SEO|Google Analytics|Google Ads|Meta Ads|Excel|Google Sheets|Power Query|VBA|Power Automate|Power Automate Desktop|Power Apps|Power Platform|UiPath|Automation Anywhere|n8n|Zapier|RPA|BPMN|SAP|Odoo|Salesforce|HubSpot|Jira|Trello|Scrum|Kanban|Gestión de proyectos|Atención al cliente|Ventas|Negociación|Contabilidad|Conciliación bancaria|Facturación electrónica|Gestión de inventario|Logística|Compras|Reservas hoteleras|Cloudbeds|Microsoft Office|Google Workspace|Inglés|Portugués|Español""".split("|")
COUNTRIES = """Uruguay|Argentina|Brasil|Chile|Paraguay|Bolivia|Perú|Colombia|Ecuador|Venezuela|México|Costa Rica|Panamá|Guatemala|Honduras|El Salvador|Nicaragua|República Dominicana|Estados Unidos|Canadá|España|Portugal|Francia|Italia|Alemania|Reino Unido|Irlanda|Países Bajos|Suiza|Australia|Nueva Zelanda|Japón|Singapur|India|Sudáfrica""".split("|")
LOCATIONS = """Montevideo|Maldonado|Punta del Este|San Carlos|Piriápolis|Punta Ballena|Pan de Azúcar|Rocha|La Paloma|Chuy|Castillos|Canelones|Ciudad de la Costa|Las Piedras|Pando|Progreso|Santa Lucía|Atlántida|Salinas|San José|Ciudad del Plata|Libertad|Colonia|Colonia del Sacramento|Carmelo|Nueva Helvecia|Juan Lacaze|Florida|Flores|Trinidad|Durazno|Paso de los Toros|Tacuarembó|Rivera|Artigas|Bella Unión|Salto|Paysandú|Río Negro|Fray Bentos|Young|Soriano|Mercedes|Dolores|Lavalleja|Minas|Treinta y Tres|Cerro Largo|Melo|Río Branco|Buenos Aires|Córdoba|Rosario|Santiago|São Paulo|Porto Alegre|Asunción|Lima|Bogotá|Ciudad de México|Madrid|Barcelona|Lisboa|Remoto desde Uruguay|Latinoamérica""".split("|")
CATALOGS = {
    "target": sorted([role for roles in ROLES_BY_GROUP.values() for role in roles], key=norm),
    "skills": sorted(SKILLS, key=norm),
    "country": COUNTRIES,
    "location": LOCATIONS,
    "seniority": LEVELS[:-1],
    "work_mode": MODES[:-1],
}
MULTIPLE_FIELDS = {"target", "skills", "seniority", "work_mode", "location", "country", "search_rubros"}


def current_choices(profile, field):
    value = profile.get(field) or ""
    if field in MULTIPLE_FIELDS:
        return [part.strip() for part in re.split(r"[,\n]", value) if part.strip()]
    return [value] if value else []


def contains_term(text, term):
    return bool(re.search(r"(?<![\w+#])" + re.escape(norm(term)) + r"(?![\w+#])", text))


def role_terms(role):
    return (role, *ROLE_ALIASES.get(role, ()))


def suggest_choices(content):
    text = " ".join(norm(content).split())
    matches = {}
    for field, limit in (("target", 6), ("skills", 22)):
        candidates = [
            (text.index(norm(term)), position, label)
            for position, label in enumerate(CATALOGS[field])
            for term in (role_terms(label) if field == "target" else (label,))
            if (len(term) > 1 or re.search(r"\b" + re.escape(term) + r"\b", content))
            and contains_term(text, term)
        ]
        matches[field] = ", ".join(list(dict.fromkeys(label for _, _, label in sorted(candidates)))[:limit])
    for field in ("country", "location"):
        candidates = [label for label in CATALOGS[field] if contains_term(text, label)]
        if len(candidates) == 1:
            matches[field] = candidates[0]
    return matches


# Geographic aliases are stable choices, independent of the strings returned
# by job portals. Department filters include their principal localities.
DEPARTMENT_CITIES = {
    "Maldonado": ("Punta del Este", "San Carlos", "Piriápolis", "Punta Ballena", "Pan de Azúcar"),
    "Canelones": ("Ciudad de la Costa", "Las Piedras", "Pando", "Progreso", "Santa Lucía", "Atlántida", "Salinas"),
    "Rocha": ("La Paloma", "Chuy", "Castillos"),
    "San José": ("Ciudad del Plata", "Libertad"),
    "Colonia": ("Colonia del Sacramento", "Carmelo", "Nueva Helvecia", "Juan Lacaze"),
    "Flores": ("Trinidad",), "Durazno": ("Paso de los Toros",),
    "Artigas": ("Bella Unión",), "Río Negro": ("Fray Bentos", "Young"),
    "Soriano": ("Mercedes", "Dolores"), "Lavalleja": ("Minas",),
    "Cerro Largo": ("Melo", "Río Branco"),
}
URUGUAYAN_LOCATIONS = tuple(LOCATIONS[:LOCATIONS.index("Buenos Aires")])
LOCATION_FILTERS = list(dict.fromkeys(["Uruguay", "Montevideo", "Maldonado", "Punta del Este",
    "Remoto desde Uruguay", "Latinoamérica", *URUGUAYAN_LOCATIONS, *DEPARTMENT_CITIES,
    *LOCATIONS[LOCATIONS.index("Buenos Aires"):], *COUNTRIES]))


def location_matches(job, place):
    """Match a human-selected city, department, country or remote region."""
    location = norm(job.get("location", ""))
    place = norm(place).strip()
    if not place:
        return True
    regional = ("latam", "latin america", "latinoamerica", "south america", "america latina", "sudamerica")
    local = contains_term(location, "uruguay") or any(contains_term(location, name) for name in URUGUAYAN_LOCATIONS)
    # Do not infer Uruguay from ambiguous cities if another country is explicit.
    foreign = any(contains_term(location, name) for name in COUNTRIES if name != "Uruguay")
    foreign = foreign or any(contains_term(location, label) for label in ("usa", "united states", "brazil", "united kingdom"))
    in_uruguay = local and (not foreign or contains_term(location, "uruguay"))
    region = any(contains_term(location, label) for label in regional)
    if place == "uruguay":
        return in_uruguay
    if place == "latinoamerica":
        return region or in_uruguay or any(contains_term(location, country) for country in COUNTRIES[:COUNTRIES.index("Estados Unidos")])
    if place == "remoto desde uruguay":
        remote_region = region or any(contains_term(location, label) for label in ("worldwide", "global", "americas"))
        restricted = any(contains_term(location, label) for label in ("north america", "emea", "europe", "asia pacific"))
        return job.get("mode") == "Remoto" and (in_uruguay or (remote_region and not restricted and not foreign))
    if any(place == norm(city) for city in URUGUAYAN_LOCATIONS) and foreign and not contains_term(location, "uruguay"):
        return False
    aliases = next((cities for department, cities in DEPARTMENT_CITIES.items() if norm(department) == place), ())
    return any(contains_term(location, value) for value in (place, *aliases))

