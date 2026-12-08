"""Mass and volume totals for the parts and assemblies in a project tree."""


def accumulate_volume_and_mass(node: dict) -> tuple[float | None, float | None]:
    """Refresh the subtree in place and return its volume in mm³ and mass in kg.

    Sum known child totals, including measured zeros. Older leaf parts may store
    only a total mass. An assembly with its own assigned density also has an
    own mass, used as its total only if no child has a known mass.
    """
    children = node.get('components')
    if not children:
        mass = node.get('mass [kg]')
        if mass is None:
            mass = node.get('total mass [kg]')
        node['total mass [kg]'] = mass
        return node.get('volume [mm^3]'), mass

    volume = mass = None
    for child in children:
        child_volume, child_mass = accumulate_volume_and_mass(child)
        if child_volume is not None:
            volume = (volume or 0) + child_volume
        if child_mass is not None:
            mass = (mass or 0) + child_mass

    # An assembly can itself have a density assigned in the component editor.
    density = node.get('density [kg/mm^3]')
    own_mass = volume * density if volume is not None and density is not None else None
    total_mass = mass if mass is not None else own_mass
    node['volume [mm^3]'] = volume
    node['mass [kg]'] = own_mass if own_mass is not None else total_mass
    node['total mass [kg]'] = total_mass
    return volume, total_mass
