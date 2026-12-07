from urllib.parse import parse_qsl, urlencode

from itoutils.django.logging import DataDogJSONFormatter as ItouDataDogJSONFormatter

from dora.core.throttling import get_client_ip


class DataDogJSONFormatter(ItouDataDogJSONFormatter):
    """Formateur JSON des logs, avec l'IP réelle du client et sans secrets d'URL.

    Le formateur d'origine retient la première adresse de `X-Forwarded-For`,
    que le client peut falsifier lorsqu'il appelle l'API directement.

    Il journalise aussi la query string complète : les paramètres porteurs
    d'un accès (empreinte `h` des orientations, jeton `token` des exports)
    sont masqués.
    """

    SENSITIVE_QUERY_PARAMS = {"h", "token"}
    FILTERED_VALUE = "[filtered]"

    def json_record(self, message, extra, record):
        log_entry_dict = super().json_record(message, extra, record)
        if "network.client.ip" in log_entry_dict:
            wsgi_request = self.get_wsgi_request()
            if wsgi_request is not None:
                log_entry_dict["network.client.ip"] = get_client_ip(wsgi_request)

        query = log_entry_dict.get("http.url_details.queryString")
        if isinstance(query, dict):
            for name in self.SENSITIVE_QUERY_PARAMS & query.keys():
                query[name] = self.FILTERED_VALUE

        url = log_entry_dict.get("http.url")
        if isinstance(url, str) and "?" in url:
            path, _, raw_query = url.partition("?")
            pairs = parse_qsl(raw_query, keep_blank_values=True)
            # Réécriture limitée aux URL concernées : le ré-encodage modifie
            # l'URL journalisée (`/`, `,`, séquences `%` invalides…).
            if any(name in self.SENSITIVE_QUERY_PARAMS for name, _ in pairs):
                pairs = [
                    (name, self.FILTERED_VALUE)
                    if name in self.SENSITIVE_QUERY_PARAMS
                    else (name, value)
                    for name, value in pairs
                ]
                log_entry_dict["http.url"] = f"{path}?{urlencode(pairs, safe='[]')}"

        return log_entry_dict
