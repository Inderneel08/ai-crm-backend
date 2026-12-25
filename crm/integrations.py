"""Explicit, operator-triggered external integrations."""
import httpx
from django.conf import settings


def sync_contact(contact):
    if not settings.HUBSPOT_ACCESS_TOKEN:
        raise ValueError('HubSpot is not configured.')
    headers = {'Authorization': 'Bearer ' + settings.HUBSPOT_ACCESS_TOKEN}
    base = 'https://api.hubapi.com/crm/v3/objects/contacts'
    properties = {'email': contact.email, 'firstname': contact.name, 'company': contact.company}
    with httpx.Client(headers=headers, timeout=20) as client:
        found = client.post(base + '/search', json={'filterGroups': [{'filters': [
            {'propertyName': 'email', 'operator': 'EQ', 'value': contact.email}]}], 'limit': 1})
        found.raise_for_status()
        results = found.json().get('results', [])
        if results:
            remote_id = results[0]['id']
            response = client.patch(base + '/' + remote_id, json={'properties': properties})
        else:
            response = client.post(base, json={'properties': properties})
        response.raise_for_status()
        return response.json()['id']
