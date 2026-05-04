import { DataTypes, Model, Optional } from 'sequelize';
import sequelize from '../config/database';

interface MenuItemAttributes {
  id: string;
  categoryId: string;
  name: string;
  description?: string;
  price: number;
  image?: string;
  isAvailable: boolean;
  isVegetarian: boolean;
  isVegan: boolean;
  isGlutenFree: boolean;
  calories?: number;
  preparationTime?: number;
  displayOrder: number;
}

interface MenuItemCreationAttributes extends Optional<MenuItemAttributes, 'id' | 'description' | 'image' | 'isVegetarian' | 'isVegan' | 'isGlutenFree' | 'calories' | 'preparationTime'> {}

class MenuItem extends Model<MenuItemAttributes, MenuItemCreationAttributes> implements MenuItemAttributes {
  public id!: string;
  public categoryId!: string;
  public name!: string;
  public description?: string;
  public price!: number;
  public image?: string;
  public isAvailable!: boolean;
  public isVegetarian!: boolean;
  public isVegan!: boolean;
  public isGlutenFree!: boolean;
  public calories?: number;
  public preparationTime?: number;
  public displayOrder!: number;
}

MenuItem.init(
  {
    id: {
      type: DataTypes.UUID,
      defaultValue: DataTypes.UUIDV4,
      primaryKey: true,
    },
    categoryId: {
      type: DataTypes.UUID,
      allowNull: false,
      field: 'category_id',
      references: {
        model: 'categories',
        key: 'id',
      },
    },
    name: {
      type: DataTypes.STRING(255),
      allowNull: false,
    },
    description: {
      type: DataTypes.TEXT,
      allowNull: true,
    },
    price: {
      type: DataTypes.DECIMAL(10, 2),
      allowNull: false,
    },
    image: {
      type: DataTypes.STRING(500),
      allowNull: true,
    },
    isAvailable: {
      type: DataTypes.BOOLEAN,
      defaultValue: true,
      field: 'is_available',
    },
    isVegetarian: {
      type: DataTypes.BOOLEAN,
      defaultValue: false,
      field: 'is_vegetarian',
    },
    isVegan: {
      type: DataTypes.BOOLEAN,
      defaultValue: false,
      field: 'is_vegan',
    },
    isGlutenFree: {
      type: DataTypes.BOOLEAN,
      defaultValue: false,
      field: 'is_gluten_free',
    },
    calories: {
      type: DataTypes.INTEGER,
      allowNull: true,
    },
    preparationTime: {
      type: DataTypes.INTEGER,
      allowNull: true,
      field: 'preparation_time',
    },
    displayOrder: {
      type: DataTypes.INTEGER,
      defaultValue: 0,
      field: 'display_order',
    },
  },
  {
    sequelize,
    modelName: 'MenuItem',
    tableName: 'menu_items',
    timestamps: true,
    underscored: true,
  }
);

export default MenuItem;
